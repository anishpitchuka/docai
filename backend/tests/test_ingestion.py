"""Upload through the API, then run the real worker code, with real Tesseract."""

import time
from uuid import UUID

import pdfs
import pytest
from sqlalchemy import select, text

from app import extraction, storage, worker
from app.config import settings
from app.db import SessionLocal, set_tenant
from app.models import Chunk


@pytest.fixture
def admin(signup):
    return signup()


def get(client, who, document):
    return client.get(f"/documents/{document['id']}", headers=who.headers).json()


def chunks_of(who, document):
    with SessionLocal() as session:
        set_tenant(session, UUID(who.tenant_id))
        rows = session.scalars(
            select(Chunk).where(Chunk.document_id == UUID(document["id"])).order_by(Chunk.position)
        )
        return [(chunk.page, " ".join(chunk.text.split())) for chunk in rows]


def change(who, document, assignments):
    """Edit the row directly, to imitate a worker that died."""
    with SessionLocal.begin() as session:
        set_tenant(session, UUID(who.tenant_id))
        session.execute(
            text(f"UPDATE documents SET {assignments} WHERE id = :id"), {"id": document["id"]}
        )


def path_of(who, document):
    return storage.file_path(UUID(who.tenant_id), UUID(document["id"]))


# --- The three files ---


def test_normal_pdf_uses_its_own_text(client, admin, upload, run_worker, monkeypatch):
    monkeypatch.setattr(extraction, "ocr", lambda *_: pytest.fail("OCR must not run"))
    document = upload(admin, pdfs.normal(), filename="Leave policy.pdf")
    assert (document["title"], document["status"]) == ("Leave policy", "queued")
    run_worker()
    done = get(client, admin, document)
    assert (done["status"], done["error"]) == ("ready", None)
    assert (done["page_count"], done["pages_done"], done["ocr_pages"]) == (2, 2, 0)
    assert chunks_of(admin, document) == [(1, pdfs.PAGES[0]), (2, pdfs.PAGES[1])]


def test_scanned_pdf_is_read_with_ocr(client, admin, upload, run_worker):
    document = upload(admin, pdfs.scanned())
    run_worker()
    done = get(client, admin, document)
    assert (done["status"], done["page_count"], done["ocr_pages"]) == ("ready", 2, 2)
    assert chunks_of(admin, document) == [(1, pdfs.PAGES[0]), (2, pdfs.PAGES[1])]


def test_broken_pdf_fails_with_a_reason_and_no_chunks(client, admin, upload, run_worker):
    document = upload(admin, pdfs.broken())
    run_worker()
    done = get(client, admin, document)
    assert done["status"] == "failed"
    assert done["error"] == "This file is damaged or is not a valid PDF"
    assert chunks_of(admin, document) == []


# --- Other files ---


GLUED = "Ifyouneedthatpleaseusethesettings"


@pytest.mark.parametrize(
    ("pypdf_text", "expected"),
    [
        (f"Leave policy. {GLUED}.", pdfs.PAGES[0]),
        ("Leave policy, read by pypdf.", "Leave policy, read by pypdf."),
    ],
    ids=["missing spaces", "normal"],
)
def test_only_a_page_with_missing_spaces_is_read_again(
    client, admin, upload, run_worker, monkeypatch, pypdf_text, expected
):
    monkeypatch.setattr("pypdf.PageObject.extract_text", lambda _: pypdf_text)
    document = upload(admin, pdfs.normal(pdfs.PAGES[:1]))
    run_worker()
    assert chunks_of(admin, document) == [(1, expected)]


def test_page_that_cannot_be_read_again_keeps_its_first_text(
    client, admin, upload, run_worker, monkeypatch
):
    monkeypatch.setattr("pypdf.PageObject.extract_text", lambda _: GLUED)
    monkeypatch.setattr("pdfplumber.open", lambda *_, **__: 1 / 0)
    document = upload(admin, pdfs.normal(pdfs.PAGES[:1]))
    run_worker()
    assert chunks_of(admin, document) == [(1, GLUED)]


def test_only_the_page_without_text_is_ocred(client, admin, upload, run_worker):
    document = upload(admin, pdfs.scanned([pdfs.PAGES[1]], native_first_page=pdfs.PAGES[0]))
    run_worker()
    done = get(client, admin, document)
    assert (done["status"], done["page_count"], done["ocr_pages"]) == ("ready", 2, 1)
    assert chunks_of(admin, document) == [(1, pdfs.PAGES[0]), (2, pdfs.PAGES[1])]


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (pdfs.normal(password="secret"), "This PDF is password-protected"),
        (pdfs.normal([" "]), "No text was found in this PDF"),
    ],
    ids=["locked", "blank"],
)
def test_unusable_pdfs_say_why(client, admin, upload, run_worker, data, error):
    document = upload(admin, data)
    run_worker()
    done = get(client, admin, document)
    assert (done["status"], done["error"]) == ("failed", error)


def test_pdf_locked_only_against_editing_is_readable(client, admin, upload, run_worker):
    document = upload(admin, pdfs.normal(password=""))
    run_worker()
    assert get(client, admin, document)["status"] == "ready"


def test_page_limit(client, admin, upload, run_worker, monkeypatch):
    monkeypatch.setattr(settings, "max_pages", 1)
    document = upload(admin, pdfs.normal())
    run_worker()
    assert get(client, admin, document)["error"] == "This PDF has more than 1 pages"


def test_slow_page_is_stopped(client, admin, upload, run_worker, monkeypatch):
    monkeypatch.setattr(extraction, "PAGE_SECONDS", 1)
    monkeypatch.setattr(extraction, "ocr", lambda *_: time.sleep(30))
    document = upload(admin, pdfs.scanned(pdfs.PAGES[:1]))
    started = time.monotonic()
    run_worker()
    assert time.monotonic() - started < 10
    assert get(client, admin, document)["error"] == "Page 1 took too long to read"


# --- Upload checks ---


def test_rejected_uploads_leave_nothing_behind(client, admin, monkeypatch):
    def post(data):
        files = {"file": ("fake.pdf", data, "application/pdf")}
        return client.post("/documents", files=files, headers=admin.headers).status_code

    assert post(b"just some text") == 415
    assert post(b"") == 415
    monkeypatch.setattr(settings, "max_upload_mb", 0)
    assert post(pdfs.normal()) == 413
    assert client.post("/documents", headers=admin.headers).status_code == 422
    assert client.get("/documents", headers=admin.headers).json() == []
    assert not (settings.upload_dir / admin.tenant_id).exists()


def test_filename_cannot_choose_where_the_file_goes(admin, upload):
    document = upload(admin, pdfs.normal(), filename="../../../etc/evil.pdf")
    assert document["title"] == "evil"
    files = list((settings.upload_dir / admin.tenant_id).iterdir())
    assert files == [path_of(admin, document)]


def test_deleting_a_document_removes_its_chunks_and_file(client, admin, upload, run_worker):
    document = upload(admin, pdfs.normal())
    run_worker()
    assert chunks_of(admin, document) and path_of(admin, document).exists()
    url = f"/documents/{document['id']}"
    assert client.delete(url, headers=admin.headers).status_code == 204
    assert chunks_of(admin, document) == [] and not path_of(admin, document).exists()


# --- The queue ---


def test_two_workers_never_get_the_same_document(admin, upload, run_worker):
    run_worker()
    ids = {upload(admin, pdfs.normal())["id"] for _ in range(2)}
    with SessionLocal() as first, SessionLocal() as second:
        # Neither has committed, so both claims are in progress at the same time.
        claims = [s.execute(text("SELECT * FROM claim_document()")).one() for s in (first, second)]
        assert {str(claim.document_id) for claim in claims} == ids


def test_document_is_retried_when_its_worker_dies(client, admin, upload, run_worker):
    run_worker()
    document = upload(admin, pdfs.normal())
    dead = worker.claim()
    assert worker.claim() is None  # still has a fresh heartbeat
    change(admin, document, "heartbeat_at = now() - interval '6 minutes'")
    retry = worker.claim()
    assert (retry.document_id, retry.attempt) == (dead.document_id, 2)
    # If the first worker was only slow, it finds out and writes nothing.
    with pytest.raises(worker.JobLost):
        worker.process(dead)
    worker.process(retry)
    assert get(client, admin, document)["status"] == "ready"
    assert len(chunks_of(admin, document)) == 2


def test_document_that_keeps_killing_the_worker_is_given_up_on(client, admin, upload, run_worker):
    run_worker()
    document = upload(admin, pdfs.normal())
    stale = "status = 'processing', attempts = 3, heartbeat_at = now() - interval '6 minutes'"
    change(admin, document, stale)
    assert worker.claim() is None
    done = get(client, admin, document)
    assert done["status"] == "failed" and "stopped 3 times" in done["error"]


def test_document_deleted_while_processing_is_dropped(
    client, admin, upload, run_worker, monkeypatch
):
    document = upload(admin, pdfs.normal())
    read_page = worker.read_page

    def read_then_delete(*args):
        client.delete(f"/documents/{document['id']}", headers=admin.headers)
        return read_page(*args)

    monkeypatch.setattr(worker, "read_page", read_then_delete)
    run_worker()
    assert chunks_of(admin, document) == []
    assert get(client, admin, document) == {"detail": "Document not found"}


def test_worker_survives_an_unexpected_error(client, admin, upload, run_worker, monkeypatch):
    def crash(*_):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(worker, "chunk", crash)
    document = upload(admin, pdfs.normal())
    run_worker()
    done = get(client, admin, document)
    assert done["error"] == "Something went wrong while processing this file"
