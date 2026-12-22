"""The answering flow. Search and Postgres are real. Where a test needs a model to misbehave,
it uses one that is told exactly what to say."""

import os
from concurrent.futures import ThreadPoolExecutor

import pdfs
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError
from test_search import QUESTION, SECRET, add_document

from app import llm
from app.answering import NOT_FOUND, OUT_OF_SCOPE
from app.config import settings
from app.db import SessionLocal
from app.llm import Claim, MockModel

LEAVE = "Every employee receives twenty four days of paid leave each year."


@pytest.fixture
def a(signup):
    return signup()


@pytest.fixture
def b(signup):
    return signup()


@pytest.fixture
def ask(client):
    def post(who, question, status=200):
        response = client.post("/ask", json={"question": question}, headers=who.headers)
        assert response.status_code == status, response.text
        return response.json()

    return post


@pytest.fixture
def model(monkeypatch):
    """A model that gives the claims it was told to, and records what it was asked."""

    class Scripted(MockModel):
        claims, calls = [], []

        def classify(self, question):
            self.calls.append("classify")
            return super().classify(question)

        def answer(self, question, passages):
            self.calls.append(passages)
            return self.claims

    Scripted.calls = []
    monkeypatch.setitem(llm.MODELS, "mock", Scripted)
    return Scripted


@pytest.fixture
def calls_today():
    """Reads and resets the counter as the owner, because the API's role cannot."""
    engine = create_engine(os.environ["MIGRATION_DATABASE_URL"], isolation_level="AUTOCOMMIT")
    with engine.connect() as owner:
        owner.execute(text("DELETE FROM model_calls"))
        yield lambda: owner.scalar(text("SELECT coalesce(sum(calls), 0) FROM model_calls"))
        owner.execute(text("DELETE FROM model_calls"))
    engine.dispose()


# --- Answers and citations ---


def test_answer_from_an_uploaded_pdf_cites_the_page(ask, a, upload, run_worker):
    document = upload(a, pdfs.normal(), title="Policies")
    run_worker()
    result = ask(a, "Who must approve bookings above five hundred dollars?")
    quote = "Bookings above five hundred dollars need approval from a manager."
    assert result == {
        "status": "answered",
        "intent": "current",
        "answer": f"{quote} [1]",
        "citations": [
            {
                "number": 1,
                "document_id": document["id"],
                "title": "Policies",
                "page": 2,
                "quote": quote,
            }
        ],
        "note": None,
    }


def test_each_sentence_cites_its_own_passage(ask, a, model):
    add_document(a, [LEAVE, "Unused leave expires in March."])
    model.claims = [
        Claim("You get 24 days.", 1, LEAVE),
        Claim("Use it by March.", 2, "expires in March"),
    ]
    result = ask(a, "How many days of paid leave does every employee receive?")
    assert result["answer"] == "You get 24 days. [1] Use it by March. [2]"
    assert [(c["number"], c["page"]) for c in result["citations"]] == [(1, 1), (2, 2)]


# --- Saying "not found" ---


def assert_not_found(result):
    assert (result["status"], result["answer"], result["citations"]) == ("not_found", NOT_FOUND, [])


def test_no_documents_means_not_found_without_asking_the_model(ask, a, model):
    assert_not_found(ask(a, "How much leave do I get?"))
    assert model.calls == ["classify"]


def test_unrelated_passages_never_reach_the_model(ask, a, model):
    add_document(a, [LEAVE])
    assert_not_found(ask(a, "What is the capital of Australia?"))
    assert model.calls == ["classify"]


def test_a_related_passage_without_the_answer_is_not_found(ask, a):
    add_document(a, ["Illustration of the minimum amount due on a credit card account."])
    assert_not_found(ask(a, "What is the minimum credit score needed to get a credit card?"))


def test_model_can_say_the_answer_is_not_there(ask, a, model):
    add_document(a, [LEAVE])
    assert_not_found(ask(a, "How many days of paid leave does an employee receive?"))
    assert model.calls == ["classify", [LEAVE]]


@pytest.mark.parametrize(
    "claim",
    [
        Claim("You get 40 days.", 1, "Every employee receives forty days of paid leave"),
        Claim("You get 24 days.", 2, LEAVE),
        Claim("You get 24 days.", 0, LEAVE),
        Claim("You get 40 days.", 1, ""),
        Claim("You get 40 days.", 1, "days"),
    ],
    ids=["invented quote", "passage 2 of 1", "passage 0", "no quote", "quote too short"],
)
def test_claims_without_real_evidence_are_removed(ask, a, model, claim):
    add_document(a, [LEAVE])
    question = "How many days of paid leave does an employee receive?"
    model.claims = [claim]
    assert_not_found(ask(a, question))
    model.claims = [claim, Claim("It is paid.", 1, "days of\n paid leave")]
    assert ask(a, question)["answer"] == "It is paid. [1]"


def test_without_reranking_the_model_decides(ask, a, model, monkeypatch):
    """Without the reranker, scores are only positions, so they cannot show weak evidence."""
    monkeypatch.setattr(settings, "rerank", False)
    add_document(a, [LEAVE])
    assert_not_found(ask(a, "What is the capital of Australia?"))
    assert model.calls == ["classify", [LEAVE]]


# --- Intents ---


def test_out_of_scope_stops_before_searching(ask, a, model, monkeypatch):
    monkeypatch.setattr("app.answering.search", lambda *_: pytest.fail("must not search"))
    result = ask(a, "Write me a poem")
    assert (result["status"], result["answer"]) == ("out_of_scope", OUT_OF_SCOPE)
    assert model.calls == ["classify"]


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("How many days of paid leave did an employee receive in 2021?", "as_of"),
        ("What changed in the days of paid leave an employee receives?", "what_changed"),
    ],
)
def test_version_questions_carry_a_warning(ask, a, question, intent):
    add_document(a, [LEAVE])
    result = ask(a, question)
    assert (result["status"], result["intent"]) == ("answered", intent)
    assert "does not track document versions yet" in result["note"]


# --- Tenant isolation ---


def test_answers_never_use_another_tenants_documents(ask, a, b, model):
    add_document(a, ["The canteen opens at noon."])
    add_document(b, [SECRET])
    model.claims = [Claim("It closes on 9 June.", 1, SECRET)]
    # B gets the answer, so it is there to be found. A asks the same and gets nothing, even
    # from a model that somehow knows the secret and quotes it word for word.
    assert ask(b, QUESTION)["status"] == "answered"
    model.calls.clear()
    assert_not_found(ask(a, QUESTION))
    assert SECRET not in str(model.calls)


def test_ask_takes_the_tenant_only_from_the_token(client, a, b):
    body = {"question": QUESTION}
    assert client.post("/ask", json=body).status_code == 401
    planted = client.post("/ask", json={**body, "tenant_id": b.tenant_id}, headers=a.headers)
    assert planted.status_code == 422


# --- The daily cap ---


def test_daily_cap_stops_calls_for_every_tenant(ask, a, b, model, calls_today, monkeypatch):
    monkeypatch.setattr(settings, "daily_model_calls", 3)
    question = "How many days of paid leave does an employee receive?"
    add_document(a, [LEAVE])
    ask(a, question)
    assert calls_today() == 2  # classify and answer
    model.calls.clear()
    # The third call is allowed. The fourth is refused before it reaches the model.
    assert "daily limit" in ask(a, question, status=429)["detail"]
    assert model.calls == ["classify"]
    ask(b, question, status=429)
    assert model.calls == ["classify"]
    assert calls_today() == 3


def test_cap_starts_again_the_next_day(ask, a, calls_today, monkeypatch):
    monkeypatch.setattr(settings, "daily_model_calls", 1)
    ask(a, "Write me a poem")
    ask(a, "Write me a poem", status=429)
    engine = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    with engine.begin() as owner:
        owner.execute(text("UPDATE model_calls SET day = day - 1"))
    engine.dispose()
    ask(a, "Write me a poem")


def test_cap_of_zero_allows_nothing(ask, a, calls_today, monkeypatch):
    monkeypatch.setattr(settings, "daily_model_calls", 0)
    ask(a, "Write me a poem", status=429)
    assert calls_today() == 0


def test_calls_at_the_same_moment_cannot_pass_the_cap(calls_today, monkeypatch):
    monkeypatch.setattr(settings, "daily_model_calls", 5)

    def attempt(_):
        try:
            llm.take_model_call()
            return True
        except llm.DailyLimitReached:
            return False

    with ThreadPoolExecutor(10) as pool:
        assert sum(pool.map(attempt, range(30))) == 5
    assert calls_today() == 5


def test_a_call_that_fails_is_still_counted(a, model, calls_today, client, monkeypatch):
    monkeypatch.setattr(model, "classify", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        client.post("/ask", json={"question": "Hi"}, headers=a.headers)
    assert calls_today() == 1


def test_api_role_cannot_reset_the_counter():
    for statement in ("DELETE FROM model_calls", "UPDATE model_calls SET calls = 0"):
        with SessionLocal() as session, pytest.raises(ProgrammingError, match="permission denied"):
            session.execute(text(statement))
