from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import AdminUser, SessionDep
from app.models import User
from app.schemas import TemporaryPasswordOut, UserIn, UserOut
from app.security import hash_password, temporary_password

router = APIRouter(prefix="/users", tags=["users"])


def find_other_user(session: Session, admin: User, user_id: UUID) -> User:
    if user_id == admin.id:
        raise HTTPException(400, "You cannot do this to your own account")
    user = session.scalar(
        select(User).where(User.id == user_id, User.tenant_id == admin.tenant_id)
    )
    if user is None:
        raise HTTPException(404, "User not found")
    return user


@router.get("")
def list_users(admin: AdminUser, session: SessionDep) -> list[UserOut]:
    users = session.scalars(
        select(User).where(User.tenant_id == admin.tenant_id).order_by(User.email)
    )
    return [UserOut.model_validate(user) for user in users]


@router.post("", status_code=201)
def add_user(body: UserIn, admin: AdminUser, session: SessionDep) -> TemporaryPasswordOut:
    """The temporary password is shown once, here. Only its hash is stored."""
    password = temporary_password()
    user = User(
        tenant_id=admin.tenant_id,
        email=body.email,
        password_hash=hash_password(password),
        role=body.role,
        must_change_password=True,
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, "This email is already registered") from None
    return TemporaryPasswordOut(user=UserOut.model_validate(user), temporary_password=password)


@router.post("/{user_id}/reset-password")
def reset_password(user_id: UUID, admin: AdminUser, session: SessionDep) -> TemporaryPasswordOut:
    user = find_other_user(session, admin, user_id)
    password = temporary_password()
    user.password_hash = hash_password(password)
    user.must_change_password = True
    return TemporaryPasswordOut(user=UserOut.model_validate(user), temporary_password=password)


@router.delete("/{user_id}", status_code=204)
def remove_user(user_id: UUID, admin: AdminUser, session: SessionDep) -> None:
    session.delete(find_other_user(session, admin, user_id))
