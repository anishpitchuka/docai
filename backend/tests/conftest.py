"""Tests run on real Postgres (RLS cannot be mocked), in a separate docai_test database."""

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pdfs
import pytest
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import create_engine, text

BACKEND = Path(__file__).parents[1]
env = {**dotenv_values(BACKEND.parent / ".env"), **os.environ}
HOST = env.get("TEST_DB_HOST", "127.0.0.1:5434")
TEST_DB = env.get("TEST_DB", "docai_test")
OWNER = f"postgresql+psycopg://docai_owner:{env['POSTGRES_PASSWORD']}@{HOST}"

# Must be set before anything imports app.config.
os.environ["DATABASE_URL"] = (
    f"postgresql+psycopg://docai_app:{env['APP_DB_PASSWORD']}@{HOST}/{TEST_DB}"
)
os.environ["MIGRATION_DATABASE_URL"] = f"{OWNER}/{TEST_DB}"
os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-characters"
os.environ["ALLOW_SIGNUP"] = "true"
# Every test client has the same address. test_limits.py sets its own, lower number.
os.environ["LOGIN_ATTEMPTS"] = "100000"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="docai-test-")

PASSWORD = "correct-horse-battery"


@pytest.fixture(scope="session", autouse=True)
def database():
    admin = create_engine(f"{OWNER}/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {TEST_DB}"))
    admin.dispose()
    command.upgrade(Config(BACKEND / "alembic.ini"), "head")


@pytest.fixture(scope="session")
def client(database):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        yield client


@dataclass
class Account:
    id: str
    tenant_id: str
    email: str
    headers: dict[str, str]


@pytest.fixture
def signup(client):
    """Create a new organisation and return its admin."""

    def make() -> Account:
        email = f"{uuid4().hex}@example.com"
        response = client.post(
            "/auth/signup", json={"organisation": "Org", "email": email, "password": PASSWORD}
        )
        assert response.status_code == 201, response.text
        return account(client, email, response.json()["access_token"])

    return make


@pytest.fixture
def add_member(client):
    """Add a member to the admin's organisation and finish their first login."""

    def make(admin: Account) -> Account:
        email = f"{uuid4().hex}@example.com"
        added = client.post("/users", json={"email": email}, headers=admin.headers)
        temporary = added.json()["temporary_password"]
        token = client.post("/auth/login", json={"email": email, "password": temporary})
        member = account(client, email, token.json()["access_token"])
        changed = client.post(
            "/auth/change-password",
            json={"current_password": temporary, "new_password": PASSWORD},
            headers=member.headers,
        )
        assert changed.status_code == 204, changed.text
        return member

    return make


@pytest.fixture
def upload(client):
    """Upload a PDF as this account and return the new document."""

    def make(who: Account, data: bytes | None = None, filename="file.pdf", **form) -> dict:
        files = {"file": (filename, data or pdfs.normal(), "application/pdf")}
        response = client.post("/documents", files=files, data=form, headers=who.headers)
        assert response.status_code == 202, response.text
        return response.json()

    return make


@pytest.fixture
def run_worker(client):
    """Process everything in the queue, using the same code as the worker container."""
    from app.worker import run_once

    def drain() -> None:
        while run_once():
            pass

    return drain


def account(client, email: str, token: str) -> Account:
    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/auth/me", headers=headers).json()
    return Account(me["id"], me["tenant_id"], email, headers)
