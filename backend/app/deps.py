from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session, set_tenant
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


def get_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Admins only")
    return user


AdminUser = Annotated[User, Depends(get_admin)]
