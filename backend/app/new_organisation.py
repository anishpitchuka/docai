"""Create an organisation from the server, so that sign-up can stay closed to everyone else.

    docker compose exec api python -m app.new_organisation "Organisation name" admin@example.com

Prints a temporary password, which the admin has to change at the first login.
"""

import sys
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal, set_tenant
from app.models import Tenant, User
from app.schemas import SignupIn
from app.security import hash_password, temporary_password


def create(organisation: str, email: str) -> str:
    password = temporary_password()
    # The same checks as the sign-up page.
    checked = SignupIn(organisation=organisation, email=email, password=password)
    with SessionLocal.begin() as session:
        tenant = Tenant(id=uuid4(), name=checked.organisation)
        set_tenant(session, tenant.id)
        session.add(tenant)
        session.flush()
        session.add(
            User(
                tenant_id=tenant.id,
                email=checked.email,
                password_hash=hash_password(password),
                role="admin",
                must_change_password=True,
            )
        )
    return password


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        print("Temporary password:", create(*sys.argv[1:]))
    except IntegrityError:
        sys.exit("This email is already registered")
