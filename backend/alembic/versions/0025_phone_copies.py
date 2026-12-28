"""Empty by default. No previous phone ever acquires a full-text grant."""

import sqlalchemy as sa

from alembic import op

revision = "0025_phone_copies"
down_revision = "0024_app_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "phone_public_copies",
        sa.Column(
            "phone_id",
            sa.String(32),
            sa.ForeignKey("phone_devices.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "article_id",
            sa.String(32),
            sa.ForeignKey("public_articles.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("approval", sa.String(64), nullable=False),
    )


def downgrade():
    raise RuntimeError("请使用升级前的备份恢复，旧版不认识单条资讯的授权记录。")
