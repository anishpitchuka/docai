from pathlib import PurePath
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Form, HTTPException, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import storage
from app.comparing import compare
from app.config import settings
from app.db import SessionLocal, set_tenant
from app.deps import AdminUser, CurrentUser, SessionDep, UploadingUser
from app.extraction import ExtractionError, draw_page
from app.models import Chunk, Document, LikelyReplacement, User
from app.schemas import ComparisonOut, DocumentIn, DocumentOut, LikelyReplacementOut, UploadIn
from app.versions import check_can_replace, check_new_date, is_earlier_version, lock_versions

router = APIRouter(prefix="/documents", tags=["documents"])


def find_document(session: Session, user: User, document_id: UUID) -> Document:
    document = session.scalar(
        select(Document).where(Document.id == document_id, Document.tenant_id == user.tenant_id)
    )
    if document is None:
        # Also the answer for another tenant's document, so its existence stays hidden.
        raise HTTPException(404, "Document not found")
    return document


def describe(session: Session, user: User, documents: list[Document]) -> list[DocumentOut]:
    """The documents, each with the older ones it seems to replace."""
    session.flush()
    guesses = session.execute(
        select(LikelyReplacement, Document)
        .join(Document, Document.id == LikelyReplacement.older_id)
        .where(
            LikelyReplacement.tenant_id == user.tenant_id,
            Document.tenant_id == user.tenant_id,
            LikelyReplacement.document_id.in_([document.id for document in documents]),
        )
        .order_by(LikelyReplacement.shared.desc())
    ).all()
    described = {document.id: DocumentOut.model_validate(document) for document in documents}
    for guess, older in guesses:
        described[guess.document_id].may_replace.append(
            LikelyReplacementOut(
                document_id=older.id,
                title=older.title,
                effective_date=older.effective_date,
                shared=guess.shared,
            )
        )
    return list(described.values())


@router.get("")
def list_documents(user: CurrentUser, session: SessionDep) -> list[DocumentOut]:
    documents = session.scalars(
        select(Document)
        .where(Document.tenant_id == user.tenant_id)
        .order_by(Document.created_at.desc())
    )
    return describe(session, user, list(documents))


@router.post("", status_code=202)
def upload_document(
    body: Annotated[UploadIn, Form(media_type="multipart/form-data")],
    user: UploadingUser,
    session: SessionDep,
) -> DocumentOut:
    """Save the file and queue it. The worker does the rest; poll the document's status."""
    upload = body.file
    if upload.size > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"The file is larger than {settings.max_upload_mb} MB")
    # Check the content, not the name or the type the browser claims.
    if b"%PDF-" not in upload.file.read(1024):
        raise HTTPException(415, "Only PDF files are supported")
    upload.file.seek(0)

    document = Document(
        id=uuid4(),
        tenant_id=user.tenant_id,
        title=body.title or PurePath(upload.filename or "").stem.strip()[:200] or "Untitled",
        created_by=user.id,
        effective_date=body.effective_date,
    )
    # Hands the database connection back while the file is sent. Otherwise a few slow uploads
    # could use up all the connections, and nobody could even sign in.
    session.commit()
    # File first: once the row is saved, the worker may look for it.
    storage.save(document.tenant_id, document.id, upload.file)
    with SessionLocal.begin() as saving:
        set_tenant(saving, document.tenant_id)
        saving.add(document)
        saving.flush()
        return DocumentOut.model_validate(document)


@router.get("/{document_id}")
def get_document(document_id: UUID, user: CurrentUser, session: SessionDep) -> DocumentOut:
    return describe(session, user, [find_document(session, user, document_id)])[0]


@router.get("/{document_id}/pages/{number}", response_class=Response)
def get_page(document_id: UUID, number: int, user: CurrentUser, session: SessionDep) -> Response:
    """One page as a picture, so a reader can check a quote against the source."""
    document = find_document(session, user, document_id)
    if not 1 <= number <= (document.page_count or 0):
        raise HTTPException(404, "This document has no such page")
    tenant_id = user.tenant_id
    # Hands the database connection back while the page is drawn.
    session.commit()
    try:
        with storage.local_copy(tenant_id, document_id) as path:
            image = draw_page(path, number)
    except ExtractionError as error:
        raise HTTPException(422, str(error)) from None
    # no-store: the browser must not keep it after signing out.
    return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/{document_id}/changes-since/{older_id}")
def get_changes(
    document_id: UUID, older_id: UUID, user: CurrentUser, session: SessionDep
) -> ComparisonOut:
    """Every difference between a document and one that it replaced, directly or not."""
    newer = find_document(session, user, document_id)
    older = find_document(session, user, older_id)
    if not is_earlier_version(session, user.tenant_id, older.id, newer.id):
        raise HTTPException(409, f"'{older.title}' is not an earlier version of '{newer.title}'")
    texts = [
        session.execute(
            select(Chunk.page, Chunk.text)
            .where(Chunk.tenant_id == user.tenant_id, Chunk.document_id == document.id)
            .order_by(Chunk.position)
        ).all()
        for document in (older, newer)
    ]
    return ComparisonOut.model_validate(compare(*texts))


@router.patch("/{document_id}")
def edit_document(
    document_id: UUID, body: DocumentIn, user: CurrentUser, session: SessionDep
) -> DocumentOut:
    """Change the title or the dates."""
    lock_versions(session, user.tenant_id)
    document = find_document(session, user, document_id)
    if "effective_date" in body.model_fields_set:
        check_new_date(session, document, body.effective_date)
    for field in body.model_fields_set:
        setattr(document, field, getattr(body, field))
    if (
        document.effective_date is not None
        and document.uncertain_from is not None
        and document.uncertain_from <= document.effective_date
    ):
        raise HTTPException(409, "uncertain_from must be after the effective date")
    return describe(session, user, [document])[0]


@router.put("/{document_id}/replaces/{older_id}")
def confirm_replacement(
    document_id: UUID, older_id: UUID, user: CurrentUser, session: SessionDep
) -> DocumentOut:
    """Yes, this document replaces that one. The only way two documents are ever linked."""
    lock_versions(session, user.tenant_id)
    newer = find_document(session, user, document_id)
    older = find_document(session, user, older_id)
    if older.replaced_by != newer.id:
        check_can_replace(newer, older)
        older.replaced_by = newer.id
        # It can only be replaced once, so any other guesses about it are settled too.
        session.execute(
            delete(LikelyReplacement).where(
                LikelyReplacement.tenant_id == user.tenant_id,
                LikelyReplacement.older_id == older.id,
            )
        )
    return describe(session, user, [newer])[0]


@router.delete("/{document_id}/replaces/{older_id}")
def reject_replacement(
    document_id: UUID, older_id: UUID, user: CurrentUser, session: SessionDep
) -> DocumentOut:
    """No, it does not. Drops the suggestion, or undoes the link if it was confirmed."""
    lock_versions(session, user.tenant_id)
    newer = find_document(session, user, document_id)
    older = find_document(session, user, older_id)
    if older.replaced_by == newer.id:
        older.replaced_by = None
    session.execute(
        delete(LikelyReplacement).where(
            LikelyReplacement.tenant_id == user.tenant_id,
            LikelyReplacement.document_id == newer.id,
            LikelyReplacement.older_id == older.id,
        )
    )
    return describe(session, user, [newer])[0]


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: UUID, admin: AdminUser, session: SessionDep) -> None:
    session.delete(find_document(session, admin, document_id))
    session.flush()
    # Before the commit: if the file cannot be deleted, the document stays and can be tried again.
    storage.delete(admin.tenant_id, document_id)
