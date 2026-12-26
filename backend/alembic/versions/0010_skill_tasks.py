"""No preexisting read permission grants task authority."""

import sqlalchemy as sa

from alembic import op

revision = "0010_skill_tasks"
down_revision = "0009_news_changes"
branch_labels = None
depends_on = None


def common():
    return (
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
    )


def upgrade():
    op.create_table(
        "skill_settings",
        *common(),
        sa.Column("skill", sa.String(40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("uses", sa.Integer(), nullable=False),
        sa.UniqueConstraint("owner_id", "skill", name="uq_owner_skill"),
    )
    op.create_table(
        "skill_tasks",
        *common(),
        sa.Column("skill", sa.String(40), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(32)),
        sa.Column("project_version", sa.Integer()),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("target", sa.String(80)),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
    )
    op.create_index("ix_skill_tasks_list", "skill_tasks", ["owner_id", "created_at", "id"])
    op.create_table(
        "skill_receipts",
        *common(),
        sa.Column("task_id", sa.String(32), nullable=False),
        sa.Column("part", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer()),
        sa.Column("quote", sa.Text()),
        sa.Column("locator", sa.Text()),
        sa.Column("pending", sa.JSON(none_as_null=True)),
        sa.Column("history", sa.JSON(), nullable=False),
        sa.UniqueConstraint("owner_id", "task_id", "part", name="uq_skill_receipt_part"),
    )


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失任务和核对记录。")
