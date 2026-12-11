"""Append-only admin activity log (order deletes, settings changes, secret rotations).

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activity_log",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("store_id", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("target", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("detail", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("ip", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False),
    )
    op.create_index("ix_activity_log_store_id", "activity_log", ["store_id"])
    op.create_index("ix_activity_log_store_id_created_at", "activity_log", ["store_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_activity_log_store_id_created_at", table_name="activity_log")
    op.drop_index("ix_activity_log_store_id", table_name="activity_log")
    op.drop_table("activity_log")
