"""Persist local sessions, previews, jobs and audit outcomes."""

import sqlalchemy as sa

from alembic import op

revision = "0001_model_access"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "browser_sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("config_revision", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_index("jobs_owner_created", "jobs", ["owner_id", "created_at"])
    op.create_table(
        "audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.String(48), nullable=False),
        sa.Column("at", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(48), nullable=False),
        sa.Column("result", sa.String(48), nullable=False),
        sa.Column("job_id", sa.String(32), nullable=True),
    )


def downgrade():
    raise RuntimeError("初始数据库包含业务记录，禁止直接清空。")
