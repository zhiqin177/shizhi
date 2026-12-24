"""Installed apps from older versions do not grant ongoing discovery."""

import sqlalchemy as sa

from alembic import op

revision = "0006_scan_permission"
down_revision = "0005_discovery"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "app_discovery",
        sa.Column("scan_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "app_discovery", sa.Column("scan_locations", sa.JSON(), nullable=False, server_default="[]")
    )


def downgrade():
    raise RuntimeError("请从升级前的本机备份恢复，以保留原有应用清单与授权。")
