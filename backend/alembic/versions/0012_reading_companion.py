"""Add local reading progress, conversations and independent note associations."""

import sqlalchemy as sa

from alembic import op

revision = "0012_reading_companion"
down_revision = "0011_reading_pins"
branch_labels = None
depends_on = None


def identity():
    return (
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
    )


def anchored(*, note=False):
    return (
        *identity(),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column(
            "pin_id",
            sa.String(32),
            sa.ForeignKey("reading_pins.id", ondelete="SET NULL" if note else "CASCADE"),
            nullable=note,
        ),
        sa.Column("pin_version", sa.Integer(), nullable=False),
    )


def upgrade():
    op.create_table(
        "reading_notes", *anchored(note=True), sa.Column("thought", sa.Text(), nullable=False)
    )
    op.create_index("ix_reading_notes_pin_id", "reading_notes", ["pin_id"])
    op.create_index("ix_reading_notes_list", "reading_notes", ["owner_id", "created_at", "id"])
    op.create_table(
        "reading_places",
        *anchored(),
        sa.Column(
            "entry_id",
            sa.String(32),
            sa.ForeignKey("library_entries.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint("owner_id", "entry_id", name="uq_place_entry"),
    )
    op.create_index("ix_reading_places_pin_id", "reading_places", ["pin_id"])
    op.create_table(
        "reading_dialogues",
        *anchored(),
        sa.Column("request_id", sa.String(32), nullable=False),
        sa.Column("opening_digest", sa.String(64), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("draft", sa.Text(), nullable=False),
        sa.Column("turn_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("owner_id", "request_id", name="uq_dialogue_request"),
    )
    op.create_index("ix_reading_dialogues_pin_id", "reading_dialogues", ["pin_id"])
    op.create_index("ix_dialogues_owner_time", "reading_dialogues", ["owner_id", "updated_at", "id"])
    op.create_table(
        "reading_turns",
        *identity(),
        sa.Column(
            "dialogue_id",
            sa.String(32),
            sa.ForeignKey("reading_dialogues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(32), nullable=False),
        sa.Column("draft_version", sa.Integer(), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("start", sa.Integer()),
        sa.Column("end", sa.Integer()),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.UniqueConstraint("dialogue_id", "number", name="uq_reading_turn_number"),
        sa.UniqueConstraint("owner_id", "request_id", name="uq_reading_turn_request"),
    )


def downgrade():
    raise RuntimeError("请从升级前的备份恢复，避免丢失阅读进度、问题和想法。")
