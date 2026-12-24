"""Keep the first installation scan separate from explicit reading grants."""

import sqlalchemy as sa

from alembic import op

revision = "0005_discovery"
down_revision = "0004_insights"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "app_discovery",
        sa.Column("owner_id", sa.String(48), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("scanned_at", sa.BigInteger(), nullable=False),
        sa.Column("apps", sa.JSON(), nullable=False),
        sa.Column("partial", sa.Boolean(), nullable=False),
        sa.Column("dismissed", sa.Boolean(), nullable=False),
    )
    op.add_column("sources", sa.Column("app_key", sa.String(48), nullable=True))


def downgrade():
    raise RuntimeError("请使用升级前的本机备份，以免丢失来源授权记录。")
