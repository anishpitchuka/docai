from ipaddress import ip_address, ip_network
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import case, func, select, text, update
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal, get_session, set_tenant
from app.models import User
from app.security import read_token

# scope="function" commits before the response is sent, so a 201 means it is saved.
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
bearer = HTTPBearer(auto_error=False)


def get_signed_in_user(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    """Verify the token, set the tenant, and load the user.

    The user is read on every request, so removing someone or changing their role takes
    effect at once instead of when their token expires.
    """
    unauthorized = HTTPException(401, "Not signed in", {"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        user_id, tenant_id = read_token(credentials.credentials)
    except ValueError:
        raise unauthorized from None
    set_tenant(session, tenant_id)
    user = session.scalar(select(User).where(User.id == user_id, User.tenant_id == tenant_id))
    if user is None:
        raise unauthorized
    return user


SignedInUser = Annotated[User, Depends(get_signed_in_user)]


def get_current_user(user: SignedInUser) -> User:
    if user.must_change_password:
        raise HTTPException(403, "Change your temporary password first")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def count_this_hour(user: User, hour, count, limit: int) -> bool:
    """Count one action in the user's `hour` and `count` columns. False if they are at the limit.

    The check and the count are one UPDATE, and Postgres locks the user's row for it, so
    requests sent at the same moment cannot pass the limit. It has its own transaction, so
    the count is kept even if the request then fails.
    """
    now = func.date_trunc("hour", func.now())
    so_far = case((hour == now, count), else_=0)
    with SessionLocal.begin() as session:
        set_tenant(session, user.tenant_id)
        counted = session.execute(
            update(User)
            .where(User.id == user.id, User.tenant_id == user.tenant_id)
            .where(so_far < limit)
            .values({hour: now, count: so_far + 1})
        )
    return counted.rowcount == 1


def take_question(user: CurrentUser) -> User:
    """Count one question for this user, or refuse it."""
    limit = settings.hourly_questions
    if not count_this_hour(user, User.question_hour, User.questions_this_hour, limit):
        raise HTTPException(
            429, f"You can ask {limit} questions an hour. Please try again after the hour."
        )
    return user


AskingUser = Annotated[User, Depends(take_question)]


def take_upload(user: CurrentUser) -> User:
    """Count one upload for this user, or refuse it. Files that are then rejected count too."""
    limit = settings.hourly_uploads
    if not count_this_hour(user, User.upload_hour, User.uploads_this_hour, limit):
        raise HTTPException(
            429, f"You can upload {limit} files an hour. Please try again after the hour."
        )
    return user


UploadingUser = Annotated[User, Depends(take_upload)]


def take_login_attempt(request: Request) -> None:
    """Count one login attempt from this address, or refuse it before the password is checked.

    Behind Caddy, uvicorn reads the visitor's address from X-Forwarded-For. Caddy writes that
    header itself, so a visitor cannot fake it.
    """
    with SessionLocal.begin() as session:
        allowed = session.scalar(
            text("SELECT take_login_attempt(:address, :cap)"),
            {"address": network(request.client.host), "cap": settings.login_attempts},
        )
    if not allowed:
        raise HTTPException(429, "Too many sign-in attempts. Please try again in 15 minutes.")


def network(address: str) -> str:
    """One home or server usually controls a whole IPv6 /64, so all of it counts as one."""
    try:
        ip = ip_address(address)
    except ValueError:
        return address
    if ip.version == 4:
        return str(ip)
    return str(ip.ipv4_mapped or ip_network((ip, 64), strict=False))


def get_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Admins only")
    return user


AdminUser = Annotated[User, Depends(get_admin)]
