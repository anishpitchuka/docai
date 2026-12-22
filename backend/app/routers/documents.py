from pathlib import PurePath
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.config import settings
from app.deps import AdminUser, CurrentUser, SessionDep
from app.models import Document, User
from app.schemas import DocumentIn, DocumentOut, UploadIn

router = APIRouter(prefix="/documents", tags=["documents"])


def find_document(session: Session, user: User, document_id: UUID) -> Document:
    document = session.scalar(
        select(Document).where(Document.id == document_id, Document.tenant_id == user.tenant_id)
    )
    if document is None:
        # Also the answer for another tenant's document, so its existence stays hidden.
        raise HTTPException(404, "Document not found")
    return document


@router.get("")
def list_documents(user: CurrentUser, session: SessionDep) -> list[DocumentOut]:
    documents = session.scalars(
        select(Document)
        .where(Document.tenant_id == user.tenant_id)
        .order_by(Document.created_at.desc())
    )
    return [DocumentOut.model_validate(document) for document in documents]


@router.post("", status_code=202)
def upload_document(
    body: Annotated[UploadIn, Form(media_type="multipart/form-data")],
    user: CurrentUser,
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
    )
    # File first: once the row is saved, the worker may look for it.
    storage.save(document.tenant_id, document.id, upload.file)
    session.add(document)
    session.flush()
    return DocumentOut.model_validate(document)


@router.get("/{document_id}")
def get_document(document_id: UUID, user: CurrentUser, session: SessionDep) -> DocumentOut:
    return DocumentOut.model_validate(find_document(session, user, document_id))


@router.patch("/{document_id}")
def rename_document(
    document_id: UUID, body: DocumentIn, user: CurrentUser, session: SessionDep
) -> DocumentOut:
    document = find_document(session, user, document_id)
    document.title = body.title
    return DocumentOut.model_validate(document)


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: UUID, admin: AdminUser, session: SessionDep, after: BackgroundTasks
) -> None:
    session.delete(find_document(session, admin, document_id))
    # Runs after the commit, so a failed delete never leaves a document without its file.
    after.add_task(storage.delete, admin.tenant_id, document_id)
