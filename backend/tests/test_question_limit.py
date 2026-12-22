"""Each user can ask a set number of questions an hour, across /ask and /search."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from sqlalchemy import text

from app.config import settings
from app.db import SessionLocal, set_tenant


@pytest.fixture
def ask(client):
    # Out of scope, so it is answered without a search and the tests stay quick.
    def post(who, path="/ask"):
        return client.post(path, json={"question": "Write me a poem"}, headers=who.headers)

    return post


def test_user_is_stopped_after_the_hourly_limit(ask, signup, monkeypatch):
    monkeypatch.setattr(settings, "hourly_questions", 2)
    user = signup()
    assert [ask(user).status_code for _ in range(3)] == [200, 200, 429]
    assert "2 questions an hour" in ask(user).json()["detail"]


def test_ask_and_search_share_one_limit(ask, signup, monkeypatch):
    monkeypatch.setattr(settings, "hourly_questions", 2)
    user = signup()
    paths = ("/search", "/ask", "/search", "/ask")
    assert [ask(user, path).status_code for path in paths] == [200, 200, 429, 429]


def test_limit_is_per_user_not_per_organisation(ask, signup, add_member, monkeypatch):
    monkeypatch.setattr(settings, "hourly_questions", 1)
    admin, stranger = signup(), signup()
    colleague = add_member(admin)
    assert [ask(admin).status_code, ask(admin).status_code] == [200, 429]
    assert ask(colleague).status_code == ask(stranger).status_code == 200


def test_limit_starts_again_the_next_hour(ask, signup, monkeypatch):
    monkeypatch.setattr(settings, "hourly_questions", 1)
    user = signup()
    assert [ask(user).status_code, ask(user).status_code] == [200, 429]
    with SessionLocal.begin() as session:
        set_tenant(session, UUID(user.tenant_id))
        session.execute(text("UPDATE users SET question_hour = question_hour - interval '1 hour'"))
    assert [ask(user).status_code, ask(user).status_code] == [200, 429]


def test_questions_at_the_same_moment_cannot_pass_the_limit(ask, signup, monkeypatch):
    monkeypatch.setattr(settings, "hourly_questions", 3)
    user = signup()
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: ask(user).status_code, range(12)))
    assert (codes.count(200), codes.count(429)) == (3, 9)


def test_refused_question_never_reaches_the_model(ask, signup, monkeypatch):
    monkeypatch.setattr(settings, "hourly_questions", 0)
    user = signup()
    monkeypatch.setattr("app.routers.ask.answer_question", lambda *_: pytest.fail("was asked"))
    assert ask(user).status_code == 429
