"""Attach confirmed revisions to local articles. Older rows get no inferred claims."""

import sqlalchemy as sa

from alembic import op

revision = "0009_news_changes"
down_revision = "0008_collection"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "news_changes",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        *(
            sa.Column(name, sa.String(size), nullable=False)
            for name, size in (
                ("event", 64),
                ("topic", 84),
                ("record", 64),
                ("publisher", 64),
                ("study", 64),
                ("role", 32),
                ("stance", 12),
                ("action", 16),
                ("request_digest", 64),
            )
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("current", sa.Boolean(), nullable=False),
        sa.Column("visible", sa.Boolean(), nullable=False),
        sa.Column("fingerprint", sa.String(64)),
        sa.Column(
            "article_id", sa.String(32), sa.ForeignKey("public_articles.id", ondelete="SET NULL")
        ),
        sa.Column("article_version", sa.Integer()),
        sa.Column("origin_id", sa.String(32)),
        sa.Column("receipt_id", sa.String(32)),
        sa.Column("source_id", sa.String(32)),
        sa.UniqueConstraint("owner_id", "record", "revision", name="uq_news_revision"),
    )
    for name, keys in (
        ("event", ["event", "topic", "current", "created_at", "id"]),
        ("story", ["fingerprint", "current"]),
        ("card", ["article_id"]),
    ):
        op.create_index("ix_news_" + name, "news_changes", ["owner_id", *keys])


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失撤回与更正决定。")
