"""Retire pre-booking handoffs with an immutable step and an operator review."""

import sqlalchemy as sa
from alembic import op

revision = "0006_relocation_return"
down_revision = "0005_room_offers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("relocation_handoffs", sa.Column("return_revision_id", sa.Text()))
    op.create_foreign_key(
        "fk_relocation_return",
        "relocation_handoffs",
        "proposal_revisions",
        ["return_revision_id", "case_id"],
        ["id", "case_id"],
    )
    op.create_unique_constraint(
        "uq_relocation_key", "relocation_handoffs", ["case_id", "idempotency_key"]
    )
    op.create_index(
        "uq_relocation_active",
        "relocation_handoffs",
        ["case_id"],
        unique=True,
        postgresql_where=sa.text("return_revision_id IS NULL"),
    )
    op.drop_constraint("uq_relocation_case", "relocation_handoffs", type_="unique")
    op.drop_constraint("ck_step_action", "relocation_steps", type_="check")
    op.create_check_constraint(
        "ck_step_action",
        "relocation_steps",
        "action IN ('claim','arrange','record','close','return')",
    )
    op.create_check_constraint(
        "ck_step_return_note", "relocation_steps", "action <> 'return' OR note IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("LOCK TABLE relocation_handoffs, relocation_steps IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM relocation_handoffs WHERE return_revision_id IS NOT NULL)"
        )
    ):
        raise RuntimeError("Cannot discard recorded returns")
    op.drop_constraint("ck_step_return_note", "relocation_steps", type_="check")
    op.drop_constraint("ck_step_action", "relocation_steps", type_="check")
    op.create_check_constraint(
        "ck_step_action", "relocation_steps", "action IN ('claim','arrange','record','close')"
    )
    op.create_unique_constraint("uq_relocation_case", "relocation_handoffs", ["case_id"])
    op.drop_index("uq_relocation_active", table_name="relocation_handoffs")
    op.drop_constraint("uq_relocation_key", "relocation_handoffs", type_="unique")
    op.drop_constraint("fk_relocation_return", "relocation_handoffs", type_="foreignkey")
    op.drop_column("relocation_handoffs", "return_revision_id")
