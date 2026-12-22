"""counts each user's questions this hour, so one person cannot use up everyone's daily calls"""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users
            ADD COLUMN question_hour timestamptz,
            ADD COLUMN questions_this_hour int NOT NULL DEFAULT 0
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN question_hour, DROP COLUMN questions_this_hour")
