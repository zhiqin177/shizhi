"""Keep user-created reading skills separate from built-in switches and queued work."""

import sqlalchemy as sa

from alembic import op

revision = "0018_skill_drafts"
down_revision = "0017_ask_reviews"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "skill_drafts",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("skill", sa.String(40), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        *(
            sa.Column(k, sa.Text(), nullable=False)
            for k in ("description", "question", "constraints", "report_format")
        ),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.UniqueConstraint("owner_id", "name", name="uq_skill_draft_name"),
    )
    op.create_index("ix_skill_draft_list", "skill_drafts", ["owner_id", "updated_at", "id"])


def downgrade():
    raise RuntimeError("请使用升级前的备份恢复，避免删除已保存的技能。")
