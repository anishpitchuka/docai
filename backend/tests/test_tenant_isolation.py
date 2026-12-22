"""Each layer is tested alone: first the API, then Postgres with no help from the API."""

from uuid import UUID, uuid4

import jwt
import pdfs
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app import worker
from app.config import settings
from app.db import SessionLocal, set_tenant


@pytest.fixture
def a(signup):
    return signup()


@pytest.fixture
def b(signup):
    return signup()


@pytest.fixture
def docs(a, b, upload, run_worker):
    """One processed document per tenant, with one chunk each. Returns their ids."""
    ids = [
        upload(who, pdfs.normal([f"Secret text {i}"]), title=f"Secret {i}")["id"]
        for i, who in enumerate((a, b))
    ]
    run_worker()
    return ids


# --- Through the API ---


def test_lists_only_contain_your_own_tenant(client, a, b, docs):
    for who, own in ((a, docs[0]), (b, docs[1])):
        documents = client.get("/documents", headers=who.headers).json()
        assert [d["id"] for d in documents] == [own]
        assert [u["id"] for u in client.get("/users", headers=who.headers).json()] == [who.id]


def test_another_tenants_document_looks_like_it_does_not_exist(client, a, b, docs):
    for path in (f"/documents/{docs[1]}", f"/documents/{uuid4()}"):
        for method, body in (("GET", None), ("PATCH", {"title": "Hacked"}), ("DELETE", None)):
            response = client.request(method, path, json=body, headers=a.headers)
            assert response.status_code == 404
            assert response.json() == {"detail": "Document not found"}
    survivor = client.get(f"/documents/{docs[1]}", headers=b.headers).json()
    assert survivor["title"] == "Secret 1"


def test_admin_cannot_touch_another_tenants_users(client, a, b):
    assert client.delete(f"/users/{b.id}", headers=a.headers).status_code == 404
    assert client.post(f"/users/{b.id}/reset-password", headers=a.headers).status_code == 404
    assert client.get("/auth/me", headers=b.headers).status_code == 200


def test_tenant_cannot_be_chosen_by_the_request(client, a, b, docs):
    form = {"title": "Planted", "tenant_id": b.tenant_id}
    files = {"file": ("a.pdf", pdfs.normal(), "application/pdf")}
    planted = client.post("/documents", data=form, files=files, headers=a.headers)
    assert planted.status_code == 422
    headers = {**a.headers, "X-Tenant-Id": b.tenant_id}
    listed = client.get(f"/documents?tenant_id={b.tenant_id}", headers=headers).json()
    assert [d["id"] for d in listed] == [docs[0]]


def test_token_naming_a_tenant_the_user_is_not_in_is_rejected(client, a, b):
    claims = {"sub": a.id, "tenant": b.tenant_id, "exp": 4102444800}
    token = jwt.encode(claims, settings.jwt_secret, algorithm="HS256")
    response = client.get("/documents", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


# --- Postgres alone: raw SQL with no tenant filter, as if a developer forgot it ---


@pytest.fixture
def as_a(a, docs):
    with SessionLocal() as session:
        set_tenant(session, UUID(a.tenant_id))
        yield session


def test_unfiltered_select_returns_only_own_rows(as_a, a, docs):
    assert [str(i) for i in as_a.scalars(text("SELECT id FROM documents"))] == [docs[0]]
    assert [str(i) for i in as_a.scalars(text("SELECT id FROM users"))] == [a.id]
    assert [str(i) for i in as_a.scalars(text("SELECT id FROM tenants"))] == [a.tenant_id]


def test_worker_stores_each_tenants_chunks_under_that_tenant(a, b, docs):
    for who, document_id, i in ((a, docs[0], 0), (b, docs[1], 1)):
        with SessionLocal() as session:
            set_tenant(session, UUID(who.tenant_id))
            rows = session.execute(text("SELECT tenant_id, document_id, text FROM chunks")).all()
        expected = (who.tenant_id, document_id, f"Secret text {i}")
        assert [(str(t), str(d), body) for t, d, body in rows] == [expected]


def test_worker_cannot_write_outside_the_tenant_it_claimed(a, b, docs):
    with SessionLocal.begin() as session:
        set_tenant(session, UUID(b.tenant_id))
        session.execute(text("UPDATE documents SET status = 'processing'"))
    # A mixed-up job, naming one tenant and the other's document, changes nothing.
    with SessionLocal() as session, pytest.raises(worker.JobLost):
        worker.save(session, worker.Job(UUID(docs[1]), UUID(a.tenant_id), 1), pages_done=9)
    # The same job with the right tenant works, so the tenant is what stopped it.
    with SessionLocal.begin() as session:
        worker.save(session, worker.Job(UUID(docs[1]), UUID(b.tenant_id), 1), status="ready")


def test_cannot_add_chunks_to_another_tenant_or_its_documents(as_a, a, b, docs):
    insert = text("""
        INSERT INTO chunks (id, tenant_id, document_id, position, page, text, embedding)
        VALUES (gen_random_uuid(), :tenant, :document, 99, 1, 'planted',
                array_fill(0, ARRAY[384])::vector)
    """)
    with pytest.raises(DBAPIError, match="row-level security"), as_a.begin_nested():
        as_a.execute(insert, {"tenant": b.tenant_id, "document": docs[1]})
    # Own tenant_id, so RLS allows it. The foreign key is what stops this one.
    with pytest.raises(IntegrityError, match="foreign key"), as_a.begin_nested():
        as_a.execute(insert, {"tenant": a.tenant_id, "document": docs[1]})


def test_unfiltered_update_and_delete_only_reach_own_rows(as_a):
    assert as_a.execute(text("UPDATE documents SET title = 'x'")).rowcount == 1
    assert as_a.execute(text("DELETE FROM documents")).rowcount == 1


def test_cannot_insert_or_move_a_row_into_another_tenant(as_a, b):
    insert = text("INSERT INTO documents (id, tenant_id, title) VALUES (:id, :tenant, 'x')")
    with pytest.raises(DBAPIError, match="row-level security"), as_a.begin_nested():
        as_a.execute(insert, {"id": uuid4(), "tenant": b.tenant_id})
    with pytest.raises(DBAPIError, match="row-level security"), as_a.begin_nested():
        as_a.execute(text("UPDATE documents SET tenant_id = :t"), {"t": b.tenant_id})


def test_document_cannot_reference_another_tenants_user(as_a, b):
    with pytest.raises(IntegrityError, match="foreign key"):
        as_a.execute(text("UPDATE documents SET created_by = :u"), {"u": b.id})


def test_no_tenant_set_means_no_rows(docs):
    with SessionLocal() as session:
        for table in ("chunks", "documents", "users", "tenants"):
            assert session.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_tenant_does_not_leak_through_a_reused_connection(a, docs):
    # A pool of one connection guarantees that the second session reuses the first one's.
    engine = create_engine(settings.database_url, pool_size=1, max_overflow=0)
    count, pid = text("SELECT count(*) FROM documents"), text("SELECT pg_backend_pid()")
    for finish in ("commit", "rollback"):
        with Session(engine) as first:
            set_tenant(first, UUID(a.tenant_id))
            assert first.scalar(count) == 1
            first_pid = first.scalar(pid)
            getattr(first, finish)()
        with Session(engine) as second:
            assert second.scalar(pid) == first_pid
            assert second.scalar(count) == 0
    engine.dispose()


# --- The setup that RLS depends on ---


def test_api_role_cannot_bypass_rls():
    with SessionLocal() as session:
        role = session.execute(text("""
            SELECT rolname, rolsuper, rolbypassrls, rolcreaterole FROM pg_roles
            WHERE rolname = current_user
        """)).one()
        owned = session.scalar(text("""
            SELECT count(*) FROM pg_class WHERE relowner = current_user::regrole
        """))
    assert tuple(role) == ("docai_app", False, False, False)
    assert owned == 0


def test_every_table_the_api_can_read_has_rls():
    """Fails if a later migration adds a table and forgets its policy."""
    with SessionLocal() as session:
        tables = session.execute(text("""
            SELECT relname, relrowsecurity FROM pg_class
            WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p')
              AND has_table_privilege(oid, 'SELECT')
        """)).all()
    assert {name for name, _ in tables} >= {"tenants", "users", "documents", "chunks"}
    assert [name for name, protected in tables if not protected] == []
