"""feedback on answers"""

from alembic import op

revision = "0007"
down_revision = "0006"

CURRENT_TENANT = "nullif(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE feedback (
            id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
            user_id uuid,
            question text NOT NULL,
            answer text NOT NULL,
            helpful boolean NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, user_id) REFERENCES users (tenant_id, id)
                ON DELETE SET NULL (user_id)
        )
    """)
    op.execute("ALTER TABLE feedback ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY tenant_isolation ON feedback
            USING (tenant_id = {CURRENT_TENANT})
            WITH CHECK (tenant_id = {CURRENT_TENANT})
    """)
    op.execute("GRANT SELECT, INSERT ON feedback TO docai_app")


def downgrade() -> None:
    op.execute("DROP TABLE feedback")
