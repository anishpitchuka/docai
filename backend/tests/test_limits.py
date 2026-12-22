"""Closed sign-up, login attempts per address, and uploads per user."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pdfs
import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.config import Settings, settings
from app.db import SessionLocal, set_tenant
from app.deps import network
from app.main import app

# --- Sign-up ---


def test_closed_signup_is_refused_and_creates_nothing(client, monkeypatch):
    body = {"organisation": "Org", "email": f"{uuid4().hex}@example.com", "password": PASSWORD}
    monkeypatch.setattr(settings, "allow_signup", False)
    assert client.get("/auth/signup").json() == {"open": False}
    assert client.post("/auth/signup", json=body).status_code == 403
    monkeypatch.setattr(settings, "allow_signup", True)
    assert client.get("/auth/signup").json() == {"open": True}
    # The email is still free, so the refused attempt left no account behind.
    assert client.post("/auth/signup", json=body).status_code == 201


def test_signup_is_closed_unless_switched_on(monkeypatch):
    monkeypatch.delenv("ALLOW_SIGNUP")
    assert Settings().allow_signup is False


def test_closed_signup_does_not_stop_logins_or_new_members(client, signup, add_member, monkeypatch):
    admin = signup()
    monkeypatch.setattr(settings, "allow_signup", False)
    assert add_member(admin).tenant_id == admin.tenant_id


# --- Login attempts ---


@pytest.fixture
def login(client):
    """Log in from a given address. Each test uses new ones, so they do not share a count."""

    def post(address, email="nobody@example.com", password="wrong-password", headers=None):
        visitor = TestClient(app, client=(address, 1234))
        body = {"email": email, "password": password}
        return visitor.post("/auth/login", json=body, headers=headers)

    return post


@pytest.fixture
def owner():
    """The API's own role cannot read or change the counts, so tests use the owner."""
    engine = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    yield engine
    engine.dispose()


def test_address_is_stopped_even_with_the_right_password(login, signup, monkeypatch):
    monkeypatch.setattr(settings, "login_attempts", 3)
    user = signup()
    assert [login("192.0.2.1", user.email).status_code for _ in range(4)] == [401, 401, 401, 429]
    assert login("192.0.2.1", user.email, PASSWORD).status_code == 429
    # Another address is not affected, so an attacker cannot lock the user out.
    assert login("192.0.2.2", user.email, PASSWORD).status_code == 200


def test_changing_the_email_does_not_help(login, monkeypatch):
    monkeypatch.setattr(settings, "login_attempts", 2)
    codes = [login("192.0.2.3", f"{n}@example.com").status_code for n in range(3)]
    assert codes == [401, 401, 429]


def test_forwarded_header_from_a_visitor_is_ignored_by_the_app(login, monkeypatch):
    """Only uvicorn reads it, and compose lets only Caddy reach uvicorn."""
    monkeypatch.setattr(settings, "login_attempts", 1)
    fakes = [{"X-Forwarded-For": f"198.51.100.{n}"} for n in range(2)]
    assert [login("192.0.2.4", headers=fake).status_code for fake in fakes] == [401, 429]


def test_attempts_start_again_in_the_next_period_and_are_forgotten(login, owner, monkeypatch):
    monkeypatch.setattr(settings, "login_attempts", 1)
    codes = [login("192.0.2.5").status_code for _ in range(2)]
    with owner.begin() as connection:
        connection.execute(
            text(
                "UPDATE login_attempts SET period = period - interval '15 minutes' "
                "WHERE address = '192.0.2.5'"
            )
        )
    codes += [login("192.0.2.5").status_code for _ in range(2)]
    assert codes == [401, 429, 401, 429]
    with owner.begin() as connection:
        connection.execute(text("UPDATE login_attempts SET period = period - interval '2 days'"))
    login("192.0.2.6")
    with owner.connect() as connection:
        left = connection.scalars(text("SELECT address FROM login_attempts")).all()
    assert left == ["192.0.2.6"]


def test_attempts_at_the_same_moment_cannot_pass_the_limit(login, monkeypatch):
    monkeypatch.setattr(settings, "login_attempts", 3)
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: login("192.0.2.7").status_code, range(12)))
    assert (codes.count(401), codes.count(429)) == (3, 9)


def test_api_role_cannot_read_or_clear_the_counts():
    for statement in ("SELECT * FROM login_attempts", "DELETE FROM login_attempts"):
        with SessionLocal() as session, pytest.raises(DBAPIError, match="permission denied"):
            session.execute(text(statement))


def test_ipv6_neighbours_count_as_one_address():
    assert network("2001:db8:1:2::1") == network("2001:db8:1:2:ffff::9") == "2001:db8:1:2::/64"
    assert network("2001:db8:1:3::1") != network("2001:db8:1:2::1")
    assert network("::ffff:192.0.2.1") == network("192.0.2.1") == "192.0.2.1"


# --- Uploads ---


@pytest.fixture
def send(client):
    def post(who, data=None):
        files = {"file": ("file.pdf", data or pdfs.normal(), "application/pdf")}
        return client.post("/documents", files=files, headers=who.headers)

    return post


def test_user_is_stopped_after_the_hourly_uploads(client, send, signup, monkeypatch):
    monkeypatch.setattr(settings, "hourly_uploads", 2)
    user = signup()
    assert [send(user).status_code for _ in range(3)] == [202, 202, 429]
    assert "2 files an hour" in send(user).json()["detail"]
    assert len(client.get("/documents", headers=user.headers).json()) == 2


def test_upload_limit_is_per_user_and_apart_from_questions(
    client, send, signup, add_member, monkeypatch
):
    monkeypatch.setattr(settings, "hourly_uploads", 1)
    monkeypatch.setattr(settings, "hourly_questions", 1)
    admin, stranger = signup(), signup()
    colleague = add_member(admin)
    assert [send(admin).status_code, send(admin).status_code] == [202, 429]
    assert send(colleague).status_code == send(stranger).status_code == 202
    body = {"question": "Write me a poem"}
    assert client.post("/ask", json=body, headers=admin.headers).status_code == 200


def test_rejected_files_count_and_the_next_hour_starts_again(send, signup, monkeypatch):
    monkeypatch.setattr(settings, "hourly_uploads", 1)
    user = signup()
    assert [send(user, b"not a pdf").status_code, send(user).status_code] == [415, 429]
    with SessionLocal.begin() as session:
        set_tenant(session, UUID(user.tenant_id))
        session.execute(text("UPDATE users SET upload_hour = upload_hour - interval '1 hour'"))
    assert send(user).status_code == 202


def test_uploads_at_the_same_moment_cannot_pass_the_limit(send, signup, monkeypatch):
    monkeypatch.setattr(settings, "hourly_uploads", 3)
    user = signup()
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: send(user).status_code, range(12)))
    assert (codes.count(202), codes.count(429)) == (3, 9)
