"""Classifications are not grants. Bind phone summaries to the reviewed introduction."""

import sqlalchemy as sa

from alembic import op

revision = "0024_app_profiles"
down_revision = "0023_phone_scopes"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "phone_summaries",
        sa.Column("intro_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("phone_summaries", sa.Column("progress", sa.JSON(), nullable=True))
    op.add_column(
        "public_articles", sa.Column("stated_time", sa.Boolean(), nullable=False, server_default="0")
    )
    op.create_table(
        "app_profiles",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("app", sa.String(48)),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("normalized_name", sa.String(160), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("schedule", sa.JSON(), nullable=False),
        sa.Column("source_id", sa.String(32), sa.ForeignKey("sources.id")),
        sa.UniqueConstraint("owner_id", "normalized_name", name="uq_app_profile_name"),
        sa.UniqueConstraint("owner_id", "app", name="uq_app_profile_app"),
        sa.UniqueConstraint("source_id", name="uq_app_profile_source"),
    )


def downgrade():
    raise RuntimeError("请使用升级前的备份恢复，旧版无法校验新的来源与摘要授权。")
