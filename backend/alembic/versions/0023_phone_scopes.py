"""Existing approved devices retain previous access. New devices start public only."""

import sqlalchemy as sa

from alembic import op

revision = "0023_phone_scopes"
down_revision = "0022_skill_receiving"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "phone_scopes",
        sa.Column(
            "phone_id",
            sa.String(32),
            sa.ForeignKey("phone_devices.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column("legacy", sa.Boolean(), nullable=False),
        sa.Column("public_news", sa.Boolean(), nullable=False),
        sa.Column("research", sa.Boolean(), nullable=False),
        sa.Column("projects", sa.Boolean(), nullable=False),
    )
    op.execute(
        "INSERT INTO phone_scopes (phone_id, owner_id, version, updated_at, legacy, public_news, research, projects) "
        "SELECT id, owner_id, 1, created_at, 1, 1, 0, 0 FROM phone_devices WHERE revoked_at IS NULL"
    )
    op.create_table(
        "phone_summaries",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column(
            "phone_id",
            sa.String(32),
            sa.ForeignKey("phone_devices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entry_id", sa.String(32), sa.ForeignKey("library_entries.id", ondelete="CASCADE")),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id", ondelete="CASCADE")),
        sa.Column("source_version", sa.Integer(), nullable=False),
        sa.Column("summary", sa.String(140), nullable=False),
        sa.CheckConstraint(
            "(entry_id IS NULL) <> (project_id IS NULL)", name="ck_phone_summary_target"
        ),
        sa.UniqueConstraint("phone_id", "entry_id", name="uq_phone_summary_entry"),
        sa.UniqueConstraint("phone_id", "project_id", name="uq_phone_summary_project"),
    )


def downgrade():
    raise RuntimeError("请使用升级前备份恢复，旧版无法执行设备范围限制。")
