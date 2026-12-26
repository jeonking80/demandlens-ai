"""평가 문항마다 누가 거절했는지와 불합격 사유를 남긴다."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE eval_cases ADD COLUMN decided_by text, ADD COLUMN reason text")


def downgrade() -> None:
    op.execute("ALTER TABLE eval_cases DROP COLUMN decided_by, DROP COLUMN reason")
