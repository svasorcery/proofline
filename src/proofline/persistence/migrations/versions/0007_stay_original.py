"""Keep a distinct operator closure after a returned, unbooked relocation."""

import sqlalchemy as sa
from alembic import op

revision = "0007_stay_original"
down_revision = "0006_relocation_return"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_step_action", "relocation_steps", type_="check")
    op.create_check_constraint(
        "ck_step_action",
        "relocation_steps",
        "action IN ('claim','arrange','record','close','return','close_without_relocation')",
    )
    op.create_check_constraint(
        "ck_step_stay",
        "relocation_steps",
        "action <> 'close_without_relocation' OR "
        "(note IS NOT NULL AND destination IS NULL AND reference IS NULL AND outcome IS NULL)",
    )


def downgrade() -> None:
    op.execute("LOCK TABLE relocation_steps IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM relocation_steps WHERE action='close_without_relocation')"
        )
    ):
        raise RuntimeError("Cannot discard recorded operator closures")
    op.drop_constraint("ck_step_stay", "relocation_steps", type_="check")
    op.drop_constraint("ck_step_action", "relocation_steps", type_="check")
    op.create_check_constraint(
        "ck_step_action",
        "relocation_steps",
        "action IN ('claim','arrange','record','close','return')",
    )
