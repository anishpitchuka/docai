from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import AdminUser, CurrentUser, SessionDep
from app.models import Document, User
from app.schemas import DocumentIn, DocumentOut

# Only titles for now. File upload arrives with ingestion in step 2.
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


@router.post("", status_code=201)
def create_document(body: DocumentIn, user: CurrentUser, session: SessionDep) -> DocumentOut:
    document = Document(tenant_id=user.tenant_id, title=body.title, created_by=user.id)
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
def delete_document(document_id: UUID, admin: AdminUser, session: SessionDep) -> None:
    session.delete(find_document(session, admin, document_id))
