"""Local project descriptions and per-source reading positions."""

import sqlalchemy as sa

from alembic import op

revision = "0020_reading_index"
down_revision = "0019_reading_space"
branch_labels = None
depends_on = None


def _columns():
    return (
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
    )


def upgrade():
    op.create_table(
        "reading_project_intros",
        *_columns(),
        sa.Column(
            "project_id",
            sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("intro", sa.String(500), nullable=False),
        sa.UniqueConstraint("owner_id", "project_id", name="uq_project_intro"),
    )
    op.create_table(
        "reading_visits",
        *_columns(),
        sa.Column("entry_id", sa.String(32), sa.ForeignKey("library_entries.id", ondelete="CASCADE")),
        sa.Column("article_id", sa.String(32), sa.ForeignKey("public_articles.id", ondelete="CASCADE")),
        sa.Column("source_version", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.UniqueConstraint("owner_id", "entry_id", name="uq_visit_entry"),
        sa.UniqueConstraint("owner_id", "article_id", name="uq_visit_article"),
        sa.CheckConstraint("(entry_id IS NULL) <> (article_id IS NULL)", name="ck_visit_source"),
    )
    op.create_index("ix_visit_order", "reading_visits", ["owner_id", "updated_at", "id"])


def downgrade():
    raise RuntimeError("请使用升级前的备份恢复，避免删除项目简介及阅读足迹。")
