"""Advisory, per-owner task preferences."""

import sqlalchemy as sa

from alembic import op

revision = "0021_model_choices"
down_revision = "0020_reading_index"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "model_choices",
        sa.Column("owner_id", sa.String(48), primary_key=True),
        sa.Column("task", sa.String(16), primary_key=True),
        sa.Column("choice", sa.String(24), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
    )


def downgrade():
    raise RuntimeError("请从升级前备份恢复，避免丢失本机模型偏好。")
