"""tenants, users, documents and row-level security"""

from alembic import op

revision = "0001"
down_revision = None

# The tenant set for this transaction. With none set this is NULL, and
# "tenant_id = NULL" is never true, so no rows are visible.
CURRENT_TENANT = "nullif(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE tenants (
            id uuid PRIMARY KEY,
            name text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE users (
            id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
            email text NOT NULL CONSTRAINT users_email_key UNIQUE
                CONSTRAINT users_email_lowercase CHECK (email = lower(email)),
            password_hash text NOT NULL,
            role text NOT NULL CONSTRAINT users_role CHECK (role IN ('admin', 'member')),
            must_change_password boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (tenant_id, id)
        )
    """)
    # Foreign-key checks ignore RLS, so the key includes tenant_id. Without it, a document
    # could point at a user in another tenant.
    op.execute("""
        CREATE TABLE documents (
            id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
            title text NOT NULL,
            created_by uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, created_by) REFERENCES users (tenant_id, id)
                ON DELETE SET NULL (created_by)
        )
    """)
    op.execute("CREATE INDEX documents_tenant_created ON documents (tenant_id, created_at)")

    for table, column in [("tenants", "id"), ("users", "tenant_id"), ("documents", "tenant_id")]:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation ON {table}
                USING ({column} = {CURRENT_TENANT})
                WITH CHECK ({column} = {CURRENT_TENANT})
        """)

    op.execute("GRANT SELECT, INSERT ON tenants TO docai_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON users, documents TO docai_app")

    # Login has to find a user before the tenant is known. This function runs as its owner,
    # so it can see past RLS, but only returns what login needs for one exact email.
    op.execute("""
        CREATE FUNCTION find_login(p_email text)
        RETURNS TABLE (user_id uuid, tenant_id uuid, password_hash text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
        AS $$
            SELECT u.id, u.tenant_id, u.password_hash
            FROM public.users u WHERE u.email = p_email
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION find_login(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION find_login(text) TO docai_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION find_login(text)")
    op.execute("DROP TABLE documents, users, tenants")
