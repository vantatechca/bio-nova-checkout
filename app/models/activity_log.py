"""Append-only admin activity log.

Deliberately a separate table from an order's own event history (``Order.add_event``): that history is
deleted along with the order, so a permanent delete -- the most sensitive action an admin can take -- would
otherwise leave no trace anywhere that it ever happened. Rows here are never deleted or edited.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.types import UTCDateTime, utcnow


class ActivityLog(Base):
    __tablename__ = "activity_log"
    __table_args__ = (Index("ix_activity_log_store_id_created_at", "store_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(BigInteger, index=True)
    action: Mapped[str] = mapped_column(String(40))  # e.g. "order.deleted", "settings.updated", "secret.rotated"
    target: Mapped[str] = mapped_column(String(200), default="")  # what it was about, e.g. an order number
    detail: Mapped[str] = mapped_column(String(500), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
