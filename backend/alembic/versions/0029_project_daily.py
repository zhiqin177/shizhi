"""Leave every existing project grant, schedule, observation and binding untouched."""

import sqlalchemy as sa

from alembic import op

revision = "0029_project_daily"
down_revision = "0028_intake_window"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("project_roots", sa.Column("daily_at", sa.String(5), nullable=True))
    op.add_column("project_roots", sa.Column("attempted_at", sa.BigInteger(), nullable=True))
    op.add_column("project_sightings", sa.Column("source_changed", sa.Boolean(), nullable=True))


def downgrade():
    raise RuntimeError("请在服务停止后从升级前的整份备份恢复，另行核对备份后的撤权记录。")
