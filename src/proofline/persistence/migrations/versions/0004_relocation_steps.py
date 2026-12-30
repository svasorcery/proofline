"""Keep executor actions and the terminal case state across restarts."""

import sqlalchemy as sa
from alembic import op

revision = "0004_relocation_steps"
down_revision = "0003_relocation_handoffs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cases", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "relocation_steps",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("handoff_id", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("destination", sa.Text()),
        sa.Column("reference", sa.Text()),
        sa.Column("outcome", sa.Text()),
        sa.Column("note", sa.Text()),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column("result_case_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["handoff_id"], ["relocation_handoffs.id"], name="fk_step_handoff"),
        sa.UniqueConstraint("handoff_id", "idempotency_key", name="uq_step_key"),
        sa.UniqueConstraint("handoff_id", "result_case_version", name="uq_step_order"),
        sa.UniqueConstraint("reference", name="uq_step_reference"),
        sa.CheckConstraint("action IN ('claim','arrange','record','close')", name="ck_step_action"),
        sa.CheckConstraint(
            "(action = 'arrange') = (destination IS NOT NULL AND reference IS NOT NULL)",
            name="ck_step_booking",
        ),
        sa.CheckConstraint(
            "(action = 'record') = (outcome IS NOT NULL AND note IS NOT NULL) "
            "AND (outcome IS NULL OR outcome IN ('completed','needs_attention'))",
            name="ck_step_result",
        ),
    )


def downgrade() -> None:
    op.execute("LOCK TABLE relocation_steps IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM relocation_steps)")):
        raise RuntimeError("Cannot discard recorded relocation steps")
    op.drop_table("relocation_steps")
    op.drop_column("cases", "closed_at")
