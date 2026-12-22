"""counts login attempts per address and uploads per user"""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users
            ADD COLUMN upload_hour timestamptz,
            ADD COLUMN uploads_this_hour int NOT NULL DEFAULT 0
    """)
    op.execute("""
        CREATE TABLE login_attempts (
            address text PRIMARY KEY,
            period timestamptz NOT NULL,
            attempts int NOT NULL
        )
    """)
    # As with model calls, the API can only call this function and never sees the addresses.
    # It also forgets addresses after a day, so they are not kept longer than they are useful.
    op.execute("""
        CREATE FUNCTION take_login_attempt(p_address text, p_cap int) RETURNS boolean
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
        AS $$
            WITH this AS (
                SELECT date_bin('15 minutes', now(), timestamptz '2000-01-01 00:00Z') AS period
            ), forgotten AS (
                DELETE FROM public.login_attempts
                WHERE period < now() - interval '1 day' AND address <> p_address
            ), taken AS (
                INSERT INTO public.login_attempts AS a (address, period, attempts)
                SELECT p_address, period, 1 FROM this WHERE p_cap > 0
                ON CONFLICT (address) DO UPDATE SET
                    period = excluded.period,
                    attempts = CASE WHEN a.period = excluded.period THEN a.attempts + 1 ELSE 1 END
                WHERE a.period <> excluded.period OR a.attempts < p_cap
                RETURNING 1
            )
            SELECT EXISTS (SELECT 1 FROM taken)
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION take_login_attempt(text, int) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION take_login_attempt(text, int) TO docai_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION take_login_attempt(text, int)")
    op.execute("DROP TABLE login_attempts")
    op.execute("ALTER TABLE users DROP COLUMN upload_hour, DROP COLUMN uploads_this_hour")
