"""Keep the project's review policy independent of individual report lifetimes."""

import sqlalchemy as sa

from alembic import op

revision = "0016_topic_review_mode"
down_revision = "0015_topic_reviews"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "topic_review_modes",
        sa.Column("owner_id", sa.String(48), primary_key=True),
        sa.Column(
            "project_id",
            sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    # A pending, failed, cancelled or rejected decision also disabled keyword fallback.
    op.execute(
        "INSERT INTO topic_review_modes (owner_id, project_id) "
        "SELECT DISTINCT r.owner_id, r.project_id FROM topic_reviews AS r "
        "JOIN projects AS p ON p.id = r.project_id AND p.owner_id = r.owner_id"
    )


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失项目的核对设置。")
