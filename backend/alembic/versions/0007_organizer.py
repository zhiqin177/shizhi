"""Add isolated, source-bound subscription curation. Existing data is not rewritten."""

import sqlalchemy as sa

from alembic import op

revision = "0007_organizer"
down_revision = "0006_scan_permission"
branch_labels = None
depends_on = None


def owned_columns():
    return [
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
    ]


def upgrade():
    op.create_table(
        "organizer_runs",
        *owned_columns(),
        sa.Column("batch", sa.String(64), nullable=False),
        sa.Column("revision", sa.String(32), nullable=False),
        sa.Column("config_revision", sa.String(40), nullable=False),
        sa.Column("prompt", sa.String(32), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("approved_at", sa.BigInteger()),
        sa.Column("finished_at", sa.BigInteger()),
        sa.Column("error", sa.String(40), nullable=False),
        sa.Column("usage", sa.JSON(), nullable=False),
    )
    op.create_index("ix_organizer_batch", "organizer_runs", ["owner_id", "batch", "created_at"])
    op.create_table(
        "organizer_items",
        *owned_columns(),
        sa.Column(
            "run_id",
            sa.String(32),
            sa.ForeignKey("organizer_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.String(32), sa.ForeignKey("public_articles.id", ondelete="CASCADE")),
        sa.Column("entry_id", sa.String(32), sa.ForeignKey("library_entries.id", ondelete="CASCADE")),
        sa.Column("source_version", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("note", sa.JSON()),
        sa.CheckConstraint("(article_id IS NULL) != (entry_id IS NULL)", name="one_input"),
        sa.UniqueConstraint("run_id", "position", name="uq_organizer_position"),
    )
    op.create_index("ix_organizer_news", "organizer_items", ["owner_id", "article_id"])
    op.create_index("ix_organizer_research", "organizer_items", ["owner_id", "entry_id"])


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，以保留原有资料和确认记录。")
