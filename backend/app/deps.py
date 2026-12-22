from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import case, func, select, update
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


def take_question(user: CurrentUser) -> User:
    """Count one question for this user, or refuse it.

    The check and the count are one UPDATE, and Postgres locks the user's row for it, so
    questions sent at the same moment cannot pass the limit. It has its own transaction, so
    the count is kept even if answering then fails.
    """
    hour = func.date_trunc("hour", func.now())
    so_far = case((User.question_hour == hour, User.questions_this_hour), else_=0)
    with SessionLocal.begin() as session:
        set_tenant(session, user.tenant_id)
        counted = session.execute(
            update(User)
            .where(User.id == user.id, User.tenant_id == user.tenant_id)
            .where(so_far < settings.hourly_questions)
            .values(question_hour=hour, questions_this_hour=so_far + 1)
        )
    if counted.rowcount == 0:
        raise HTTPException(
            429,
            f"You can ask {settings.hourly_questions} questions an hour. "
            "Please try again after the hour.",
        )
    return user


AskingUser = Annotated[User, Depends(take_question)]


def get_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Admins only")
    return user


AdminUser = Annotated[User, Depends(get_admin)]
