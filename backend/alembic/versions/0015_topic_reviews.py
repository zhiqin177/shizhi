"""Add retrieval decisions without migrating or copying stored report content."""

import sqlalchemy as sa

from alembic import op

revision = "0015_topic_reviews"
down_revision = "0014_reading_translations"
branch_labels = None
depends_on = None


def upgrade():
    parents = {
        "project_id": "projects",
        "entry_id": "library_entries",
    }
    op.create_table(
        "topic_reviews",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        *(
            sa.Column(
                key, sa.String(32), sa.ForeignKey(f"{parent}.id", ondelete="CASCADE"), nullable=False
            )
            for key, parent in parents.items()
        ),
        sa.Column("project_version", sa.Integer(), nullable=False),
        sa.Column("entry_version", sa.Integer(), nullable=False),
        sa.Column("edition_id", sa.String(32), nullable=False),
        sa.Column("link_id", sa.String(32), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("instance", sa.String(32), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.UniqueConstraint("owner_id", "request_id", name="uq_topic_review_request"),
        sa.UniqueConstraint(
            "owner_id",
            "project_id",
            "project_version",
            "entry_id",
            "entry_version",
            "edition_id",
            "link_id",
            name="uq_topic_review_revision",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected', 'unavailable', 'cancelled')",
            name="ck_topic_review_status",
        ),
        sa.CheckConstraint("length(request_id) BETWEEN 1 AND 64", name="ck_topic_review_request"),
        sa.CheckConstraint(
            "length(binding) = 64 AND length(fingerprint) = 64", name="ck_topic_review_hashes"
        ),
        sa.CheckConstraint(
            "project_version > 0 AND entry_version > 0", name="ck_topic_review_versions"
        ),
    )
    for key in parents:
        op.create_index(f"ix_topic_reviews_{key}", "topic_reviews", [key])


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失已确认的选题判定。")
