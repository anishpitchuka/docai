"""effective dates, which document replaced which, and likely replacements to ask about"""

from alembic import op

revision = "0006"
down_revision = "0005"

CURRENT_TENANT = "nullif(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    # The link is on the old document, because one new document often replaces several old
    # ones. A document is in force from its own effective date until its replacement's, so no
    # end date is stored that could disagree with the replacement.
    #
    # As before, the foreign key includes tenant_id, so a link cannot cross tenants. Deleting
    # the new document clears the link, which puts the old one back in force.
    #
    # uncertain_from is for a known gap: the publisher changed the text on that date, but that
    # version was never uploaded. Answers from then on are marked as uncertain.
    op.execute("""
        ALTER TABLE documents
            ADD COLUMN effective_date date,
            ADD COLUMN uncertain_from date CONSTRAINT documents_uncertain_after_effective
                CHECK (uncertain_from > effective_date),
            ADD COLUMN replaced_by uuid CONSTRAINT documents_not_own_replacement
                CHECK (replaced_by <> id),
            ADD FOREIGN KEY (tenant_id, replaced_by) REFERENCES documents (tenant_id, id)
                ON DELETE SET NULL (replaced_by)
    """)
    op.execute("CREATE INDEX documents_replaced_by ON documents (tenant_id, replaced_by)")

    # Guesses waiting for a yes or no. Nothing in search or answering reads this table, so a
    # guess has no effect until someone confirms it.
    op.execute("""
        CREATE TABLE likely_replacements (
            tenant_id uuid NOT NULL,
            document_id uuid NOT NULL,
            older_id uuid NOT NULL,
            shared real NOT NULL,
            PRIMARY KEY (tenant_id, document_id, older_id),
            FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id)
                ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, older_id) REFERENCES documents (tenant_id, id)
                ON DELETE CASCADE
        )
    """)
    op.execute("ALTER TABLE likely_replacements ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY tenant_isolation ON likely_replacements
            USING (tenant_id = {CURRENT_TENANT})
            WITH CHECK (tenant_id = {CURRENT_TENANT})
    """)
    op.execute("GRANT SELECT, INSERT, DELETE ON likely_replacements TO docai_app")


def downgrade() -> None:
    op.execute("DROP TABLE likely_replacements")
    op.execute("""
        ALTER TABLE documents
            DROP CONSTRAINT documents_tenant_id_replaced_by_fkey,
            DROP COLUMN replaced_by, DROP COLUMN uncertain_from,
            DROP COLUMN effective_date
    """)
