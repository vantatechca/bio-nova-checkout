"""Repair: ensure deep2k_sid column and order_receipts table exist.

Idempotent repair for 0016/0017 which may not have applied on TiDB
(MySQL does not support transactional DDL, so Alembic can mark a revision
done while the underlying ALTER TABLE / CREATE TABLE failed).

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect, text
from sqlalchemy.dialects import mysql

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def _column_exists(conn, table: str, column: str) -> bool:
    result = conn.execute(
        text(
            "SELECT COUNT(*) FROM information_schema.columns "
            "WHERE table_schema = DATABASE() "
            "AND table_name = :t AND column_name = :c"
        ),
        {"t": table, "c": column},
    )
    return bool(result.scalar())


def _table_exists(conn, table: str) -> bool:
    result = conn.execute(
        text(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_name = :t"
        ),
        {"t": table},
    )
    return bool(result.scalar())


def upgrade() -> None:
    conn = op.get_bind()

    # 0016: deep2k_sid on orders
    if not _column_exists(conn, "orders", "deep2k_sid"):
        op.add_column("orders", sa.Column("deep2k_sid", sa.String(200), nullable=False, server_default=""))

    # 0017: order_receipts table
    if not _table_exists(conn, "order_receipts"):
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
    pass  # repair migration; no teardown
