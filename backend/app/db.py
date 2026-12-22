from collections.abc import Iterator
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(engine)


def get_session() -> Iterator[Session]:
    """One transaction per request: commit on success, roll back on any error."""
    with SessionLocal.begin() as session:
        yield session


def set_tenant(session: Session, tenant_id: UUID) -> None:
    """Tell Postgres which tenant this transaction belongs to.

    The final `true` makes the setting local to the transaction, so it is gone before the
    connection goes back to the pool.
    """
    session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": str(tenant_id)},
    )
