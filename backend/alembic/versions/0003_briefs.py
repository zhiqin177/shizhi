"""Add scheduled issues, references and revocable read-only devices."""

import sqlalchemy as sa

from alembic import op

revision = "0003_briefs"
down_revision = "0002_library"
branch_labels = None
depends_on = None


def owned():
    return (
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
    )


def upgrade():
    op.create_table(
        "brief_clocks",
        *owned(),
        sa.Column("next_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("owner_id", name="uq_brief_clock"),
    )
    op.create_table(
        "brief_issues",
        *owned(),
        sa.Column("cutoff", sa.BigInteger(), nullable=False),
        sa.Column("pending", sa.Integer(), nullable=False),
        sa.Column("incomplete", sa.Integer(), nullable=False),
        sa.Column("synced_at", sa.BigInteger()),
        sa.UniqueConstraint("owner_id", "cutoff", name="uq_brief_cutoff"),
    )
    op.create_table(
        "brief_lines",
        *owned(),
        sa.Column(
            "issue_id",
            sa.String(32),
            sa.ForeignKey("brief_issues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column(
            "edition_id", sa.String(32), sa.ForeignKey("library_versions.id", ondelete="SET NULL")
        ),
        sa.Column("event_id", sa.String(32), sa.ForeignKey("project_events.id", ondelete="SET NULL")),
        sa.UniqueConstraint("owner_id", "edition_id", name="uq_brief_edition"),
    )
    op.create_index("ix_brief_lines_page", "brief_lines", ["owner_id", "issue_id", "position"])
    op.create_table(
        "phone_pair_grants",
        *owned(),
        sa.Column("label", sa.String(30), nullable=False),
        sa.Column("proof", sa.String(64)),
        sa.Column("sealed", sa.Text(), nullable=False),
        sa.Column("public_key", sa.String(87), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.UniqueConstraint("owner_id", name="uq_phone_grant"),
    )
    op.create_table(
        "phone_devices",
        *owned(),
        sa.Column("label", sa.String(30), nullable=False),
        sa.Column("sealed", sa.Text()),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
        sa.Column("revoked_at", sa.BigInteger()),
    )
    op.create_index("ix_phone_owner", "phone_devices", ["owner_id", "expires_at"])


def downgrade():
    raise RuntimeError("请保留已生成的简报与设备授权历史，禁止降级删除。")
