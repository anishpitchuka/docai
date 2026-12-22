"""What search finds, and proof that it never finds another tenant's chunks."""

import os
from uuid import UUID, uuid4

import pdfs
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal, set_tenant
from app.models import Chunk, Document
from app.ranking import embed_chunks
from app.search import search

STAGES = [
    pytest.param({"use_words": False, "rerank": False}, id="vector"),
    pytest.param({"use_words": True, "rerank": False}, id="hybrid"),
    pytest.param({"use_words": True, "rerank": True}, id="reranked"),
]
SECRET = "The merger with Northwind closes on the ninth of June for eighty million dollars."
QUESTION = "When does the Northwind merger close?"


def add_document(who, texts: list[str], title="Doc", **fields) -> UUID:
    """Store chunks directly, one per page. The upload path has its own test below."""
    document_id = uuid4()
    with SessionLocal.begin() as session:
        set_tenant(session, UUID(who.tenant_id))
        session.add(
            Document(
                id=document_id,
                tenant_id=UUID(who.tenant_id),
                title=title,
                status="ready",
                **fields,
            )
        )
        session.flush()
        for number, (body, vector) in enumerate(zip(texts, embed_chunks(texts), strict=True)):
            session.add(
                Chunk(
                    tenant_id=UUID(who.tenant_id),
                    document_id=document_id,
                    position=number,
                    page=number + 1,
                    text=body,
                    embedding=vector,
                )
            )
    return document_id


def search_as(who, question, **options):
    with SessionLocal() as session:
        set_tenant(session, UUID(who.tenant_id))
        return search(session, UUID(who.tenant_id), question, **options)


@pytest.fixture
def a(signup):
    return signup()


@pytest.fixture
def b(signup):
    return signup()


@pytest.fixture
def without_rls():
    """A session as the owner role, which row-level security does not apply to.

    With that safety net gone, only the filter written in the query is left to do the job.
    """
    engine = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    with Session(engine) as session:
        yield session
    engine.dispose()


# --- Tenant isolation ---


@pytest.mark.parametrize("options", STAGES)
def test_search_never_returns_another_tenants_chunks(a, b, options):
    own = add_document(a, ["The canteen opens at noon."])
    secret = add_document(b, [SECRET])
    # B finds it, so it is there to be found. A asks the same thing and gets only its own.
    assert [r.document_id for r in search_as(b, QUESTION, **options)] == [secret]
    for question in (QUESTION, SECRET):
        assert [r.document_id for r in search_as(a, question, **options)] == [own]


@pytest.mark.parametrize("options", STAGES)
def test_the_query_filters_by_tenant_without_help_from_rls(a, b, without_rls, options):
    """B has more matching chunks than each search puts forward. If the filter ran after the
    LIMIT, they would take every place and A would get nothing."""
    own = add_document(a, ["The canteen opens at noon.", "The Northwind canteen is closed."])
    add_document(b, [f"{SECRET} Copy {i}." for i in range(settings.search_candidates + 5)])
    visible = text("SELECT count(DISTINCT tenant_id) FROM chunks WHERE tenant_id IN (:a, :b)")
    assert without_rls.scalar(visible, {"a": a.tenant_id, "b": b.tenant_id}) == 2
    results = search(without_rls, UUID(a.tenant_id), QUESTION, **options)
    assert [r.document_id for r in results] == [own, own]


@pytest.mark.parametrize("options", STAGES)
def test_rls_protects_search_if_the_wrong_tenant_is_passed(a, b, options):
    add_document(b, [SECRET])
    with SessionLocal() as session:
        set_tenant(session, UUID(a.tenant_id))
        assert search(session, UUID(b.tenant_id), QUESTION, **options) == []
    with SessionLocal() as session:  # no tenant set at all
        assert search(session, UUID(b.tenant_id), QUESTION, **options) == []


def test_search_endpoint_takes_the_tenant_only_from_the_token(client, a, b):
    add_document(b, [SECRET])
    body = {"question": QUESTION}
    assert len(client.post("/search", json=body, headers=b.headers).json()) == 1
    assert client.post("/search", json=body, headers=a.headers).json() == []
    assert client.post("/search", json=body).status_code == 401
    planted = client.post("/search", json={**body, "tenant_id": b.tenant_id}, headers=a.headers)
    assert planted.status_code == 422


# --- Finding things ---


def test_uploaded_pdf_can_be_searched_by_meaning(client, a, upload, run_worker):
    document = upload(a, pdfs.normal(), title="Policies")
    run_worker()
    body = {"question": "How much holiday do staff get?", "limit": 1}
    [result] = client.post("/search", json=body, headers=a.headers).json()
    assert (result["document_id"], result["title"], result["page"]) == (
        document["id"],
        "Policies",
        1,
    )
    assert result["text"].startswith("Leave policy")


def test_word_search_adds_exact_matches_that_vectors_miss(a, monkeypatch):
    """The vector search is made to prefer page 1, with room for only one candidate, so
    page 2 can only arrive through the word search."""
    texts = ["How to fix an error in the billing system.", "ZX81Q: replace the fuse."]
    add_document(a, texts)
    monkeypatch.setattr(settings, "search_candidates", 1)
    monkeypatch.setattr("app.search.embed_question", lambda _: embed_chunks(texts[:1])[0])
    question = "What does code ZX81Q mean?"
    vector_only = search_as(a, question, use_words=False, rerank=False)
    assert [r.page for r in vector_only] == [1]
    assert {r.page for r in search_as(a, question, rerank=False)} == {1, 2}
    # The reranker then puts the exact match first.
    assert search_as(a, question, rerank=True)[0].page == 2


@pytest.mark.parametrize("on", [False, True])
def test_reranking_follows_the_setting(client, a, monkeypatch, on):
    assert settings.rerank is True  # on unless someone turns it off
    add_document(a, ["The canteen opens at noon."])
    calls = []
    monkeypatch.setattr(settings, "rerank", on)
    monkeypatch.setattr("app.search.relevance", lambda _, texts: calls.append(1) or [0.0])
    body = {"question": "When is lunch?"}
    assert len(client.post("/search", json=body, headers=a.headers).json()) == 1
    assert bool(calls) is on


@pytest.mark.parametrize("question", ["the of and", "a & b | !c <-> 'd", "https://x.io/?a=1&b=2"])
def test_odd_questions_do_not_break_the_query(a, question):
    add_document(a, ["The canteen opens at noon."])
    assert len(search_as(a, question)) == 1


def test_question_must_not_be_empty_or_huge(client, a):
    for question in ("", "   ", "x" * 1001):
        response = client.post("/search", json={"question": question}, headers=a.headers)
        assert response.status_code == 422
