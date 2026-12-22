from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.db import set_tenant
from app.deps import SessionDep, SignedInUser, take_login_attempt
from app.models import Tenant, User
from app.schemas import ChangePasswordIn, LoginIn, MeOut, SignupIn, SignupOut, TokenOut, UserOut
from app.security import create_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/signup")
def signup_status() -> SignupOut:
    """Lets the sign-in page hide what would be refused."""
    return SignupOut(open=settings.allow_signup)


@router.post("/signup", status_code=201)
def signup(body: SignupIn, session: SessionDep) -> TokenOut:
    """Create an organisation and its first admin."""
    if not settings.allow_signup:
        raise HTTPException(403, "Sign-up is closed. Ask your organisation's admin to add you.")
    tenant = Tenant(id=uuid4(), name=body.organisation)
    set_tenant(session, tenant.id)
    session.add(tenant)
    session.flush()
    user = User(
        tenant_id=tenant.id,
        email=body.email,
        password_hash=hash_password(body.password),
        role="admin",
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, "This email is already registered") from None
    return TokenOut(access_token=create_token(user.id, tenant.id))


@router.post("/login", dependencies=[Depends(take_login_attempt)])
def login(body: LoginIn, session: SessionDep) -> TokenOut:
    found = session.execute(
        text("SELECT user_id, tenant_id, password_hash FROM find_login(:email)"),
        {"email": body.email},
    ).one_or_none()
    if not verify_password(body.password, found.password_hash if found else None):
        raise HTTPException(401, "Wrong email or password")
    return TokenOut(access_token=create_token(found.user_id, found.tenant_id))


@router.get("/me")
def me(user: SignedInUser, session: SessionDep) -> MeOut:
    tenant = session.get_one(Tenant, user.tenant_id)
    return MeOut(**UserOut.model_validate(user).model_dump(), organisation=tenant.name)


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordIn, user: SignedInUser) -> None:
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is wrong")
    if body.new_password == body.current_password:
        raise HTTPException(400, "Choose a different password")
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
