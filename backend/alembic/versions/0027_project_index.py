"""Empty by design. Prior project names, chat handles and events cannot grant directory access."""

import sqlalchemy as sa

from alembic import op

revision = "0027_project_index"
down_revision = "0026_skill_authoring"
branch_labels = None
depends_on = None


def _owned():
    return (
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("identity", sa.String(64), nullable=False),
    )


def upgrade():
    op.create_table(
        "project_roots",
        *_owned(),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("location", sa.Text(), nullable=False),
        sa.Column("automatic", sa.Boolean(), nullable=False),
        sa.Column("checked_at", sa.BigInteger(), nullable=False),
        sa.Column("next_check", sa.BigInteger(), nullable=False),
        sa.Column("issue", sa.String(40)),
        sa.UniqueConstraint("owner_id", "identity", name="uq_project_root"),
    )
    op.create_index("ix_project_root_due", "project_roots", ["automatic", "next_check"])
    op.create_table(
        "project_sightings",
        *_owned(),
        sa.Column(
            "root_id",
            sa.String(32),
            sa.ForeignKey("project_roots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("location", sa.Text(), nullable=False),
        sa.Column("strength", sa.String(8), nullable=False),
        sa.Column("signals", sa.JSON(), nullable=False),
        sa.Column("shape", sa.String(64)),
        sa.Column("source_count", sa.Integer(), nullable=False),
        sa.Column("latest_at", sa.BigInteger()),
        sa.Column("ignored", sa.Boolean(), nullable=False),
        sa.Column("present", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("owner_id", "root_id", "identity", name="uq_project_sighting"),
    )
    op.create_table(
        "project_bindings",
        *_owned(),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("shape", sa.String(64)),
        sa.UniqueConstraint("owner_id", "identity", name="uq_project_binding_folder"),
        sa.UniqueConstraint("owner_id", "project_id", name="uq_project_binding_project"),
    )


def downgrade():
    raise RuntimeError("请在服务停止后从升级前的整份备份恢复，另行核对备份后的撤权记录。")
