"""Keep operator-verified document roles with the immutable revision."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008_withdrawal_proof"
down_revision = "0007_stay_original"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("proposal_revisions", sa.Column("withdrawal_proof", JSONB(), nullable=True))


def downgrade() -> None:
    op.execute("LOCK TABLE proposal_revisions IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM proposal_revisions WHERE withdrawal_proof IS NOT NULL)"
        )
    ):
        raise RuntimeError("Cannot discard recorded withdrawal evidence")
    op.drop_column("proposal_revisions", "withdrawal_proof")
