"""Preserve existing grants and the legacy scheduler. No schedule is inferred on upgrade."""

import sqlalchemy as sa

from alembic import op

revision = "0008_collection"
down_revision = "0007_organizer"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sources", sa.Column("collection_schedule", sa.JSON(none_as_null=True)))
    op.add_column("sources", sa.Column("next_collection_at", sa.BigInteger()))
    op.add_column("sync_runs", sa.Column("scheduled_for", sa.BigInteger()))
    op.create_index("ix_sources_next_collection", "sources", ["next_collection_at"])


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，以保留已确认的收集计划。")
