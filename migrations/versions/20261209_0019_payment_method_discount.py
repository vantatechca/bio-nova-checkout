"""A payment method can now carry a discount_percent (off the subtotal); orders record how much that took off.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("discount", sa.BigInteger(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("orders", "discount")
