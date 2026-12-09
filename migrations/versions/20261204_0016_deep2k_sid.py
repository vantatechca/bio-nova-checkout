"""Add deep2k_sid to orders for paid order postback (Deep2K Section 11.2).

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("deep2k_sid", sa.String(length=200), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("orders", "deep2k_sid")
