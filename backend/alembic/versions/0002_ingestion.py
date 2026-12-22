"""document processing status, chunks, and the function that hands work to the worker"""

from alembic import op

revision = "0002"
down_revision = "0001"

CURRENT_TENANT = "nullif(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE documents
            ADD COLUMN status text NOT NULL DEFAULT 'queued' CONSTRAINT documents_status
                CHECK (status IN ('queued', 'processing', 'ready', 'failed')),
            ADD COLUMN error text,
            ADD COLUMN page_count int,
            ADD COLUMN pages_done int NOT NULL DEFAULT 0,
            ADD COLUMN ocr_pages int NOT NULL DEFAULT 0,
            ADD COLUMN attempts int NOT NULL DEFAULT 0,
            ADD COLUMN heartbeat_at timestamptz,
            ADD UNIQUE (tenant_id, id)
    """)
    # Documents from step 1 are only titles.
    op.execute("UPDATE documents SET status = 'failed', error = 'No file was uploaded'")
    op.execute("""
        CREATE INDEX documents_unfinished ON documents (created_at)
            WHERE status IN ('queued', 'processing')
    """)

    # As in 0001, the foreign key includes tenant_id, so a chunk cannot belong to a
    # different tenant than its document.
    op.execute("""
        CREATE TABLE chunks (
            id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL,
            document_id uuid NOT NULL,
            position int NOT NULL,
            page int NOT NULL,
            text text NOT NULL,
            UNIQUE (tenant_id, document_id, position),
            FOREIGN KEY (tenant_id, document_id) REFERENCES documents (tenant_id, id)
                ON DELETE CASCADE
        )
    """)
    op.execute("ALTER TABLE chunks ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY tenant_isolation ON chunks
            USING (tenant_id = {CURRENT_TENANT})
            WITH CHECK (tenant_id = {CURRENT_TENANT})
    """)
    # Chunks are never edited, and are only removed along with their document.
    op.execute("GRANT SELECT, INSERT ON chunks TO docai_app")

    # The worker serves every tenant, so it has to find work before a tenant is known. Like
    # find_login, this runs as its owner to see past RLS, and returns only ids. The worker
    # then sets that tenant and does everything else under RLS.
    #
    # A document whose worker died stops sending heartbeats. It is handed out again after 5
    # minutes, up to 3 attempts in all. SKIP LOCKED lets several workers claim at once
    # without waiting for each other or taking the same document.
    op.execute("""
        CREATE FUNCTION claim_document()
        RETURNS TABLE (document_id uuid, tenant_id uuid, attempt int)
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
        AS $$
            UPDATE public.documents
            SET status = 'failed',
                error = 'Processing stopped 3 times. The file may be too complex.'
            WHERE status = 'processing' AND attempts >= 3
              AND heartbeat_at < now() - interval '5 minutes';

            UPDATE public.documents d
            SET status = 'processing', attempts = d.attempts + 1, heartbeat_at = now(),
                pages_done = 0, ocr_pages = 0
            WHERE d.id = (
                SELECT w.id FROM public.documents w
                WHERE w.status = 'queued'
                   OR (w.status = 'processing' AND w.attempts < 3
                       AND w.heartbeat_at < now() - interval '5 minutes')
                ORDER BY w.created_at
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            )
            RETURNING d.id, d.tenant_id, d.attempts;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION claim_document() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION claim_document() TO docai_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION claim_document()")
    op.execute("DROP TABLE chunks")
    op.execute("""
        ALTER TABLE documents
            DROP COLUMN status, DROP COLUMN error, DROP COLUMN page_count,
            DROP COLUMN pages_done, DROP COLUMN ocr_pages, DROP COLUMN attempts,
            DROP COLUMN heartbeat_at,
            DROP CONSTRAINT documents_tenant_id_id_key
    """)
