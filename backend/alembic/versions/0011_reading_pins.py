"""Preserve existing entries. Only explicit selections can acquire an attachment."""

import sqlalchemy as sa

from alembic import op

revision = "0011_reading_pins"
down_revision = "0010_skill_tasks"
branch_labels = None
depends_on = None


def common():
    return (
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column("binding", sa.String(1024), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
    )


def upgrade():
    op.create_table(
        "reading_pins",
        *common(),
        sa.Column(
            "entry_id",
            sa.String(32),
            sa.ForeignKey("library_entries.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index("ix_reading_owner_time", "reading_pins", ["owner_id", "created_at", "id"])
    op.create_table(
        "reading_figures",
        *common(),
        sa.Column(
            "pin_id",
            sa.String(32),
            sa.ForeignKey("reading_pins.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("original", sa.LargeBinary(), nullable=False),
    )
    op.create_index(
        "ix_reading_owner_pin", "reading_figures", ["owner_id", "pin_id", "created_at", "id"]
    )

    op.create_table(
        "reading_favorite_runs",
        sa.Column(
            "entry_id",
            sa.String(32),
            sa.ForeignKey("library_entries.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("owner_id", sa.String(48), primary_key=True),
        sa.Column("start_version", sa.Integer(), nullable=False),
        sa.Column("end_version", sa.Integer(), nullable=False),
    )


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失选文与附图。")
