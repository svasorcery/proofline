"""Persist a single internal relocation handoff per case, bound to its review."""

import sqlalchemy as sa
from alembic import op

revision = "0003_relocation_handoffs"
down_revision = "0002_guest_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "relocation_handoffs",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("case_id", sa.Text(), nullable=False),
        sa.Column("proposal_revision_id", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column("result_case_version", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("case_id", name="uq_relocation_case"),
        sa.ForeignKeyConstraint(
            ["proposal_revision_id", "case_id"],
            ["proposal_revisions.id", "proposal_revisions.case_id"],
            name="fk_relocation_proposal",
        ),
        sa.ForeignKeyConstraint(
            ["proposal_revision_id"],
            ["review_decisions.proposal_revision_id"],
            name="fk_relocation_review",
        ),
    )


def downgrade() -> None:
    op.execute("LOCK TABLE relocation_handoffs IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM relocation_handoffs)")):
        raise RuntimeError("Cannot discard recorded relocation handoffs")
    op.drop_table("relocation_handoffs")
