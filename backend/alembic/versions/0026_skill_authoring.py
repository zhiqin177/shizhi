"""One-shot, owner-bound writing receipts. No grants or devices are created."""

import sqlalchemy as sa

from alembic import op

revision = "0026_skill_authoring"
down_revision = "0025_phone_copies"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "skill_authoring",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("session_tag", sa.String(64), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.CheckConstraint(
            "status IN ('preview','pending','done','failed','cancelled','delivered')",
            name="ck_skill_author_status",
        ),
    )
    op.create_index("ix_skill_author_expiry", "skill_authoring", ["owner_id", "created_at"])


def downgrade():
    raise RuntimeError("请在隔离状态下使用升级前的完整备份恢复，勿丢弃助写确认记录。")
