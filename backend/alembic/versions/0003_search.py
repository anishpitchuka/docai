"""what search needs on each chunk: a vector for meaning and a word list for keywords"""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Chunks made before this step have no vector, so their documents are read again.
    op.execute("""
        UPDATE documents SET status = 'queued', attempts = 0, pages_done = 0, ocr_pages = 0
        WHERE status = 'ready'
    """)
    op.execute("DELETE FROM chunks")

    # 384 numbers is the size the embedding model produces. Postgres fills in `words` by
    # itself, so it can never disagree with the text.
    #
    # There is deliberately no vector (HNSW) or GIN index. The unique index from 0002 starts
    # with tenant_id, so Postgres goes straight to one tenant's chunks and compares them all,
    # which is exact. HNSW is approximate and filters by tenant after searching, so a small
    # tenant could get too few results. GIN would not be used: under row-level security,
    # Postgres must check the tenant before it runs a text match.
    op.execute("""
        ALTER TABLE chunks
            ADD COLUMN embedding vector(384) NOT NULL,
            ADD COLUMN words tsvector NOT NULL
                GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE chunks DROP COLUMN words, DROP COLUMN embedding")
    op.execute("DROP EXTENSION vector")
