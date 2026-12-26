"""Persist display preferences separately from the active companion pointer."""

import sqlalchemy as sa

from alembic import op

revision = "0019_reading_space"
down_revision = "0018_skill_drafts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reading_spaces",
        sa.Column("owner_id", sa.String(48), primary_key=True),
        sa.Column("settings_version", sa.Integer(), nullable=False),
        sa.Column("session_version", sa.Integer(), nullable=False),
        sa.Column("preferences", sa.Text(), nullable=True),
        sa.Column(
            "dialogue_id",
            sa.String(32),
            sa.ForeignKey("reading_dialogues.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_reading_spaces_dialogue_id", "reading_spaces", ["dialogue_id"])


def downgrade():
    raise RuntimeError("请从升级前备份恢复，避免丢失阅读设置。")
