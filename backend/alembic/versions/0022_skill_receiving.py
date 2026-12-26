"""Explicit local handoffs, acknowledgements and fragments waiting for owner approval."""

import sqlalchemy as sa

from alembic import op

revision = "0022_skill_receiving"
down_revision = "0021_model_choices"
branch_labels = None
depends_on = None


def _common():
    return (
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
    )


def upgrade():
    op.create_table(
        "skill_local_deliveries",
        *_common(),
        sa.Column(
            "task_id",
            sa.String(32),
            sa.ForeignKey("skill_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("acknowledged_at", sa.BigInteger()),
        sa.UniqueConstraint("owner_id", "task_id", name="uq_local_delivery"),
    )
    op.create_table(
        "skill_local_fragments",
        *_common(),
        sa.Column(
            "delivery_id",
            sa.String(32),
            sa.ForeignKey("skill_local_deliveries.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("body", sa.Text()),
        sa.Column("discarded_at", sa.BigInteger()),
        sa.UniqueConstraint("owner_id", "delivery_id", "binding", name="uq_local_fragment"),
    )
    op.create_index(
        "ix_local_fragments", "skill_local_fragments", ["owner_id", "delivery_id", "created_at", "id"]
    )


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失签收与待核对的回报。")
