"""Background processing. Run with: python -m app.worker

The documents table is the queue, so there is no broker to run, and a document and its
place in the queue are saved in the same transaction.
"""

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import storage
from app.chunking import chunk
from app.config import settings
from app.db import SessionLocal, set_tenant
from app.extraction import ExtractionError, open_pdf, read_page
from app.models import Chunk, Document
from app.ranking import count_tokens, embed_chunks
from app.versions import suggest_replacements

log = logging.getLogger("worker")

EMBED_BATCH = 32


@dataclass(frozen=True)
class Job:
    document_id: UUID
    tenant_id: UUID
    attempt: int


class JobLost(Exception):
    """The document was deleted, or another worker has taken it over."""


def claim() -> Job | None:
    with SessionLocal.begin() as session:
        row = session.execute(text("SELECT * FROM claim_document()")).one_or_none()
        return Job(*row) if row else None


def save(session: Session, job: Job, **values) -> None:
    """Update the document, but only while this attempt still owns it."""
    set_tenant(session, job.tenant_id)
    result = session.execute(
        update(Document)
        .where(
            Document.id == job.document_id,
            Document.tenant_id == job.tenant_id,
            Document.status == "processing",
            Document.attempts == job.attempt,
        )
        .values(heartbeat_at=func.now(), **values)
    )
    if result.rowcount == 0:
        raise JobLost


def process(job: Job) -> None:
    with storage.local_copy(job.tenant_id, job.document_id) as path:
        chunks = read(job, path)
    for start in range(0, len(chunks), EMBED_BATCH):
        batch = chunks[start : start + EMBED_BATCH]
        for item, embedding in zip(batch, embed_chunks([c.text for c in batch]), strict=True):
            item.embedding = embedding
        # Keeps the heartbeat fresh while a long document is embedded.
        with SessionLocal.begin() as session:
            save(session, job)
    # One transaction, so a document is never "ready" with only some of its chunks.
    with SessionLocal.begin() as session:
        save(session, job, status="ready", error=None)
        session.add_all(chunks)
        session.flush()
        suggest_replacements(session, job.tenant_id, job.document_id)


def read(job: Job, path: Path) -> list[Chunk]:
    """The text of every page, in chunks, saving the progress as it goes."""
    reader = open_pdf(path)
    page_count = len(reader.pages)
    with SessionLocal.begin() as session:
        save(session, job, page_count=page_count)

    chunks: list[Chunk] = []
    ocr_pages = 0
    for number in range(1, page_count + 1):
        page_text, used_ocr = read_page(reader, path, number)
        ocr_pages += used_ocr
        # Chunks never cross a page, so every citation points at exactly one page.
        parts = chunk(page_text, settings.chunk_tokens, settings.chunk_overlap_tokens, count_tokens)
        for part in parts:
            chunks.append(
                Chunk(
                    tenant_id=job.tenant_id,
                    document_id=job.document_id,
                    position=len(chunks),
                    page=number,
                    text=part,
                )
            )
        with SessionLocal.begin() as session:
            save(session, job, pages_done=number, ocr_pages=ocr_pages)

    if not chunks:
        raise ExtractionError("No text was found in this PDF")
    return chunks


def run_once() -> bool:
    """Process one document. Returns False when there is nothing to do."""
    job = claim()
    if job is None:
        return False
    log.info("processing %s, attempt %s", job.document_id, job.attempt)
    try:
        try:
            process(job)
            log.info("ready %s", job.document_id)
        except (JobLost, OperationalError, storage.StorageDown):
            raise
        except Exception as error:
            if isinstance(error, ExtractionError):
                message = str(error)
            else:
                log.exception("unexpected error in %s", job.document_id)
                message = "Something went wrong while processing this file"
            with SessionLocal.begin() as session:
                save(session, job, status="failed", error=message)
            log.info("failed %s: %s", job.document_id, message)
    except JobLost:
        log.info("dropped %s: deleted or taken over", job.document_id)
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    log.info("waiting for documents")
    while True:
        try:
            worked = run_once()
        except (OperationalError, storage.StorageDown):
            # The document keeps its claim and is retried once its heartbeat is stale.
            log.exception("database or file storage unavailable")
            worked = False
        if not worked:
            time.sleep(1)


if __name__ == "__main__":
    main()
