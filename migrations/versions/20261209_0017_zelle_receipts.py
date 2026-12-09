"""Add order_receipts table for Zelle payment evidence (receipt file + bank ref).

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "order_receipts",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "order_number",
            sa.BigInteger(),
            sa.ForeignKey("orders.number", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("submitted_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("file_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("file_type", sa.String(80), nullable=False, server_default=""),
        sa.Column("file_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_data", mysql.MEDIUMBLOB(), nullable=True),
        sa.Column("bank_ref", sa.String(200), nullable=False, server_default=""),
    )
    op.create_index("ix_order_receipts_order_number", "order_receipts", ["order_number"])


def downgrade() -> None:
    op.drop_index("ix_order_receipts_order_number", table_name="order_receipts")
    op.drop_table("order_receipts")
