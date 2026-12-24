"""Add local Grok Bot evidence, personal choices and revocable reading references."""

import sqlalchemy as sa

from alembic import op

revision = "0004_insights"
down_revision = "0003_briefs"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "public_articles",
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("stated_date", sa.Boolean(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("published_at", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("topic", sa.String(length=120), nullable=False),
        sa.Column("facts", sa.JSON(), nullable=False),
        sa.Column("reviewed", sa.Boolean(), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "fingerprint", name="uq_public_origin"),
    )
    op.create_index("ix_public_arrival", "public_articles", ["owner_id", "updated_at"], unique=False)
    op.create_index("ix_public_date", "public_articles", ["owner_id", "published_at"], unique=False)
    op.create_index(
        "ix_public_topic", "public_articles", ["owner_id", "topic", "published_at"], unique=False
    )
    op.create_table(
        "reading_preferences",
        sa.Column("prefer", sa.JSON(), nullable=False),
        sa.Column("reduce", sa.JSON(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=True),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("confirmed_at", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", name="uq_reading_choice"),
    )
    op.create_table(
        "daily_origins",
        sa.Column("current", sa.Boolean(), nullable=False),
        sa.Column("entry_id", sa.String(length=32), nullable=False),
        sa.Column("article_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["article_id"], ["public_articles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["entry_id"], ["library_entries.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "entry_id", "article_id", name="uq_daily_trace"),
    )
    op.create_index("ix_daily_article", "daily_origins", ["owner_id", "article_id"], unique=False)
    op.create_table(
        "public_bookmarks",
        sa.Column("target", sa.String(length=48), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=True),
        sa.Column("article_id", sa.String(length=32), nullable=True),
        sa.Column("recipe", sa.JSON(), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["article_id"], ["public_articles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "target", name="uq_saved_target"),
    )
    op.create_table(
        "brief_public_lines",
        sa.Column("issue_id", sa.String(length=32), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("article_id", sa.String(length=32), nullable=True),
        sa.Column("article_version", sa.Integer(), nullable=True),
        sa.Column("event_id", sa.String(length=32), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["article_id"], ["public_articles.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["event_id"], ["project_events.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["issue_id"], ["brief_issues.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_press_order", "brief_public_lines", ["owner_id", "issue_id", "position"], unique=False
    )


def downgrade():
    raise RuntimeError("请保留已收录资料和偏好，禁止降级删除。")
