"""counts model calls per day, across all tenants, so the bill has a ceiling"""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE model_calls (
            day date PRIMARY KEY,
            calls int NOT NULL
        )
    """)
    # The API gets no access to the table, only to this function, which can add one call and
    # nothing else. The check and the count are a single statement, and Postgres locks the
    # row, so requests at the same moment cannot both take the last call.
    op.execute("""
        CREATE FUNCTION take_model_call(p_cap int) RETURNS boolean
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
        AS $$
            WITH taken AS (
                INSERT INTO public.model_calls AS m (day, calls)
                SELECT (now() AT TIME ZONE 'UTC')::date, 1 WHERE p_cap > 0
                ON CONFLICT (day) DO UPDATE SET calls = m.calls + 1 WHERE m.calls < p_cap
                RETURNING 1
            )
            SELECT EXISTS (SELECT 1 FROM taken)
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION take_model_call(int) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION take_model_call(int) TO docai_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION take_model_call(int)")
    op.execute("DROP TABLE model_calls")
