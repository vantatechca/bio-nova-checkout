"""Deep2K checkout-progress event outbox, and the checkout_id Deep2K hands back once a session is first reported.

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-30
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

MediumText = sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql")

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deep2k_events",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("created_at", mysql.DATETIME(fsp=3), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("payload", MediumText, nullable=False),
        sa.Column("state", sa.String(length=10), nullable=False, server_default="pending"),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", mysql.DATETIME(fsp=3), nullable=True),
    )
    op.create_index("ix_deep2k_events_session_id", "deep2k_events", ["session_id"])
    op.create_index("ix_deep2k_events_state_next_attempt_at", "deep2k_events", ["state", "next_attempt_at"])

    op.add_column("checkout_sessions", sa.Column("deep2k_checkout_id", sa.String(length=200), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("checkout_sessions", "deep2k_checkout_id")

    op.drop_index("ix_deep2k_events_state_next_attempt_at", table_name="deep2k_events")
    op.drop_index("ix_deep2k_events_session_id", table_name="deep2k_events")
    op.drop_table("deep2k_events")
