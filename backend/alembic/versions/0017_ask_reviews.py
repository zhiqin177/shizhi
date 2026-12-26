"""Add owner-scoped dispatch reservations only. No copies of local material."""

import sqlalchemy as sa

from alembic import op

revision = "0017_ask_reviews"
down_revision = "0016_topic_review_mode"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ask_reviews",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        *(
            sa.Column(k, sa.String(n), nullable=False)
            for k, n in (
                ("request_id", 32),
                ("instance", 32),
                ("anchor", 64),
                ("binding", 64),
                ("fingerprint", 64),
                ("status", 16),
                ("decision", 16),
                ("indices", 6),
            )
        ),
        sa.UniqueConstraint("owner_id", "request_id", name="uq_ask_request"),
        sa.UniqueConstraint("owner_id", "anchor", name="uq_ask_anchor"),
        sa.UniqueConstraint("owner_id", "binding", name="uq_ask_binding"),
        sa.CheckConstraint(
            "status IN ('pending','done','unavailable','cancelled')", name="ck_ask_status"
        ),
    )


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失核对记录并重复发送。")
