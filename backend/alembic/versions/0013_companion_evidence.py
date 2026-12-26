"""Persist consent-bound sentence positions and prevent a duplicate dispatch."""

import sqlalchemy as sa

from alembic import op

revision = "0013_companion_evidence"
down_revision = "0012_reading_companion"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "reading_evidence",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column(
            "dialogue_id",
            sa.String(32),
            sa.ForeignKey("reading_dialogues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("draft_version", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(32), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("anchor", sa.String(64), nullable=False),
        sa.Column("result", sa.Text()),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.UniqueConstraint("dialogue_id", "draft_version", name="uq_evidence_version"),
        sa.UniqueConstraint("owner_id", "request_id", name="uq_evidence_request"),
    )


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失已确认的核对记录。")
