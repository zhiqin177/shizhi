"""Optional time limits and a separate cursor for one-shot collection."""

import sqlalchemy as sa

from alembic import op

revision = "0028_intake_window"
down_revision = "0027_project_index"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sync_runs", sa.Column("intake_window", sa.JSON(), nullable=True))
    op.add_column("sync_runs", sa.Column("intake_cursor", sa.JSON(), nullable=True))


def downgrade():
    raise RuntimeError("请在服务停止后从升级前的整份备份恢复，另行核对备份后的撤权记录。")
