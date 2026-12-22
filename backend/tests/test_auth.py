from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from conftest import PASSWORD

from app.config import settings


def login(client, email, password):
    return client.post("/auth/login", json={"email": email, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_signup_creates_an_admin_who_can_log_in(client, signup):
    admin = signup()
    response = login(client, admin.email.upper(), PASSWORD)
    me = client.get("/auth/me", headers=bearer(response.json()["access_token"])).json()
    assert (me["id"], me["tenant_id"], me["role"]) == (admin.id, admin.tenant_id, "admin")


def test_login_gives_the_same_error_for_wrong_password_and_unknown_email(client, signup):
    wrong = login(client, signup().email, "wrong-password")
    unknown = login(client, "nobody@example.com", PASSWORD)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_an_email_can_only_be_registered_once(client, signup):
    first, second = signup(), signup()
    again = {"organisation": "X", "email": first.email, "password": PASSWORD}
    assert client.post("/auth/signup", json=again).status_code == 409
    added = client.post("/users", json={"email": first.email}, headers=second.headers)
    assert added.status_code == 409


def test_temporary_password_must_be_changed_before_anything_else(client, signup):
    admin = signup()
    email = f"{uuid4().hex}@example.com"
    added = client.post("/users", json={"email": email}, headers=admin.headers)
    temporary = added.json()["temporary_password"]
    headers = bearer(login(client, email, temporary).json()["access_token"])

    assert client.get("/documents", headers=headers).status_code == 403
    same = {"current_password": temporary, "new_password": temporary}
    assert client.post("/auth/change-password", json=same, headers=headers).status_code == 400
    change = {"current_password": temporary, "new_password": PASSWORD}
    assert client.post("/auth/change-password", json=change, headers=headers).status_code == 204
    assert client.get("/documents", headers=headers).status_code == 200
    assert login(client, email, temporary).status_code == 401
    assert login(client, email, PASSWORD).status_code == 200


def test_member_can_use_documents_but_not_delete_them_or_manage_users(client, signup, add_member):
    admin = signup()
    member = add_member(admin)
    created = client.post("/documents", json={"title": "Leave policy"}, headers=member.headers)
    assert created.status_code == 201
    url = f"/documents/{created.json()['id']}"

    renamed = client.patch(url, json={"title": "Leave policy 2"}, headers=member.headers)
    assert renamed.json()["title"] == "Leave policy 2"
    assert client.delete(url, headers=member.headers).status_code == 403
    assert client.get("/users", headers=member.headers).status_code == 403
    new_user = {"email": "x@example.com"}
    assert client.post("/users", json=new_user, headers=member.headers).status_code == 403
    assert client.delete(f"/users/{admin.id}", headers=member.headers).status_code == 403
    reset = client.post(f"/users/{admin.id}/reset-password", headers=member.headers)
    assert reset.status_code == 403
    assert client.delete(url, headers=admin.headers).status_code == 204
    assert client.get(url, headers=admin.headers).status_code == 404


def test_removed_user_is_locked_out_at_once_and_their_documents_stay(client, signup, add_member):
    admin = signup()
    member = add_member(admin)
    doc = client.post("/documents", json={"title": "Kept"}, headers=member.headers).json()
    assert client.delete(f"/users/{member.id}", headers=admin.headers).status_code == 204
    assert client.get("/documents", headers=member.headers).status_code == 401
    kept = client.get(f"/documents/{doc['id']}", headers=admin.headers).json()
    assert (kept["title"], kept["created_by"]) == ("Kept", None)


def test_admin_can_reset_a_members_password(client, signup, add_member):
    admin = signup()
    member = add_member(admin)
    reset = client.post(f"/users/{member.id}/reset-password", headers=admin.headers).json()
    assert login(client, member.email, PASSWORD).status_code == 401
    assert login(client, member.email, reset["temporary_password"]).status_code == 200


def test_admin_cannot_remove_themselves(client, signup):
    admin = signup()
    assert client.delete(f"/users/{admin.id}", headers=admin.headers).status_code == 400


@pytest.mark.parametrize("case", ["missing", "garbage", "wrong key", "expired", "unsigned"])
def test_untrusted_tokens_are_rejected(client, signup, case):
    admin = signup()
    claims = {
        "sub": admin.id,
        "tenant": admin.tenant_id,
        "exp": datetime.now(UTC) + timedelta(minutes=5),
    }
    old = {**claims, "exp": datetime.now(UTC) - timedelta(minutes=5)}
    headers = {
        "missing": {},
        "garbage": bearer("not-a-token"),
        "wrong key": bearer(jwt.encode(claims, "x" * 40, algorithm="HS256")),
        "expired": bearer(jwt.encode(old, settings.jwt_secret, algorithm="HS256")),
        "unsigned": bearer(jwt.encode(claims, None, algorithm="none")),
    }[case]
    assert client.get("/documents", headers=headers).status_code == 401
    # The same claims, properly signed, do work: the rejection is about trust.
    good = bearer(jwt.encode(claims, settings.jwt_secret, algorithm="HS256"))
    assert client.get("/documents", headers=good).status_code == 200
