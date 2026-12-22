import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.config import settings

ALGORITHM = "HS256"
_hasher = PasswordHasher()
# Checked when an email is unknown, so that login takes as long as it does for a real user.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe())


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except VerifyMismatchError:
        return False
    return password_hash is not None


def temporary_password() -> str:
    return secrets.token_urlsafe(12)


def create_token(user_id: UUID, tenant_id: UUID) -> str:
    claims = {
        "sub": str(user_id),
        "tenant": str(tenant_id),
        "exp": datetime.now(UTC) + timedelta(minutes=settings.jwt_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def read_token(token: str) -> tuple[UUID, UUID]:
    """Return (user_id, tenant_id). Raises ValueError if the token cannot be trusted."""
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub", "tenant"]},
        )
    except jwt.InvalidTokenError as error:
        raise ValueError("invalid token") from error
    return UUID(claims["sub"]), UUID(claims["tenant"])
