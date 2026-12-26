"""Durable per-selection translation claims. No existing row is changed."""

import sqlalchemy as sa

from alembic import op

revision = "0014_reading_translations"
down_revision = "0013_companion_evidence"
branch_labels = None
depends_on = None


def upgrade():
    name = "reading_translations"
    op.create_table(
        name,
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column(
            "pin_id",
            sa.String(32),
            sa.ForeignKey("reading_pins.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("pin_version", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(32), nullable=False),
        sa.Column("instance", sa.String(32), nullable=False),
        sa.Column("binding", sa.String(64), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("result", sa.String(4096)),
    )
    op.create_index("uq_translation_revision", name, ["pin_id", "pin_version"], unique=True)
    op.create_index("uq_translation_request", name, ["owner_id", "request_id"], unique=True)


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失选文翻译。")
