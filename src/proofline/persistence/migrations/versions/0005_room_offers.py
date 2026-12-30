"""Bind room confirmations to the reviewed offer without rewriting old snapshots."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005_room_offers"
down_revision = "0004_relocation_steps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("proposal_revisions", sa.Column("room_offer", JSONB(), nullable=True))


def downgrade() -> None:
    op.execute("LOCK TABLE proposal_revisions IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM proposal_revisions WHERE room_offer IS NOT NULL)")
    ):
        raise RuntimeError("Cannot discard recorded room offers")
    op.drop_column("proposal_revisions", "room_offer")
