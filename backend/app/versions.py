"""Which document replaces which, and which are in force on a date.

The worker only ever suggests a replacement. The link is made when a user confirms it.
"""

from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Document


def today() -> date:
    return datetime.now(UTC).date()


# For each other document: how much of the older one reappears in the newer one? A chunk
# reappears if the newer document has a chunk with nearly the same meaning. Measuring from the
# older side still works when a short circular becomes one chapter of a long one.
#
# If both have effective dates, the later one is the newer. Otherwise it is the new upload.
# A document that has already been replaced is not suggested again.
SUGGEST = text("""
    INSERT INTO likely_replacements (tenant_id, document_id, older_id, shared)
    SELECT :tenant_id, newer_id, older_id, shared
    FROM (
        SELECT pair.newer_id, pair.older_id, avg((nearest.similarity >= :close)::int) AS shared
        FROM (
            SELECT CASE WHEN other.effective_date > this.effective_date
                        THEN other.id ELSE this.id END AS newer_id,
                   CASE WHEN other.effective_date > this.effective_date
                        THEN this.id ELSE other.id END AS older_id
            FROM documents this
            JOIN documents other ON other.tenant_id = :tenant_id AND other.id <> this.id
            WHERE this.tenant_id = :tenant_id AND this.id = :document_id
              AND other.status = 'ready' AND other.replaced_by IS NULL
              AND (other.effective_date = this.effective_date) IS NOT TRUE
        ) pair
        JOIN chunks o ON o.tenant_id = :tenant_id AND o.document_id = pair.older_id
        CROSS JOIN LATERAL (
            SELECT max(1 - (o.embedding <=> n.embedding)) AS similarity
            FROM chunks n
            WHERE n.tenant_id = :tenant_id AND n.document_id = pair.newer_id
        ) nearest
        GROUP BY pair.newer_id, pair.older_id
    ) measured
    WHERE shared >= :enough
""")


def suggest_replacements(session: Session, tenant_id: UUID, document_id: UUID) -> None:
    session.execute(
        SUGGEST,
        {
            "tenant_id": tenant_id,
            "document_id": document_id,
            "close": settings.version_chunk_similarity,
            "enough": settings.version_shared_chunks,
        },
    )


LINEAGE = text("""
    WITH RECURSIVE versions AS (
        SELECT id, title, effective_date FROM documents
        WHERE tenant_id = :tenant_id AND id = :document_id
        UNION
        SELECT d.id, d.title, d.effective_date FROM documents d
        JOIN versions v ON d.replaced_by = v.id
        WHERE d.tenant_id = :tenant_id
    )
    SELECT id, title, effective_date FROM versions
    ORDER BY effective_date DESC NULLS LAST, id
    LIMIT :limit
""")


def lineage(session: Session, tenant_id: UUID, document_id: UUID, limit: int) -> list:
    """This document and everything it replaced, directly or through others. Oldest first."""
    rows = session.execute(
        LINEAGE, {"tenant_id": tenant_id, "document_id": document_id, "limit": limit}
    )
    return list(reversed(rows.all()))


def is_earlier_version(session: Session, tenant_id: UUID, older: UUID, newer: UUID) -> bool:
    """Did `newer` replace `older`, directly or through others?"""
    rows = session.execute(LINEAGE, {"tenant_id": tenant_id, "document_id": newer, "limit": None})
    return older != newer and older in {row.id for row in rows}


def lock_versions(session: Session, tenant_id: UUID) -> None:
    """One version change at a time per organisation, held until the transaction ends. The
    rules below compare several documents, which must not change in the middle of a check."""
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(tenant_id), 0))))


def check_can_replace(newer: Document, older: Document) -> None:
    """Dates must increase along a chain. That also makes a circle of replacements impossible."""
    if newer.id == older.id:
        raise HTTPException(409, "A document cannot replace itself")
    if older.replaced_by is not None:
        raise HTTPException(409, f"'{older.title}' has already been replaced")
    if newer.status != "ready":
        raise HTTPException(409, f"'{newer.title}' has not been processed yet")
    if newer.effective_date is None:
        raise HTTPException(
            409,
            f"Set the effective date of '{newer.title}' first. "
            f"'{older.title}' stops applying on that day.",
        )
    if older.effective_date is not None and older.effective_date >= newer.effective_date:
        raise HTTPException(
            409, f"'{newer.title}' must take effect after '{older.title}', which it replaces"
        )


def check_new_date(session: Session, document: Document, effective_date: date | None) -> None:
    """The same rule, when a date is changed after the documents were linked."""
    is_newer, latest_older = session.execute(
        select(func.count() > 0, func.max(Document.effective_date)).where(
            Document.tenant_id == document.tenant_id, Document.replaced_by == document.id
        )
    ).one()
    if is_newer and effective_date is None:
        raise HTTPException(409, "This document replaces another, so it needs an effective date")
    if effective_date is None:
        return
    if latest_older is not None and effective_date <= latest_older:
        raise HTTPException(409, f"The document it replaces took effect on {latest_older}")
    replacement = session.scalar(
        select(Document.effective_date).where(
            Document.tenant_id == document.tenant_id, Document.id == document.replaced_by
        )
    )
    if replacement is not None and effective_date >= replacement:
        raise HTTPException(409, f"Its replacement took effect on {replacement}")
