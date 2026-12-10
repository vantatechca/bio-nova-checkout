from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, ForeignKey, Integer, String
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.types import UTCDateTime, utcnow

if TYPE_CHECKING:
    from app.models.order import Order

ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "application/pdf"}
MAX_RECEIPT_BYTES = 3 * 1024 * 1024  # 3 MB


class OrderReceipt(Base):
    __tablename__ = "order_receipts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_number: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("orders.number", ondelete="CASCADE"), index=True
    )
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    file_name: Mapped[str] = mapped_column(String(200), default="")
    file_type: Mapped[str] = mapped_column(String(80), default="")  # MIME type
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    # Deferred: loading an order (or the orders list) should never pull the file bytes along with it -- only
    # the download endpoint, which touches this column directly, triggers the extra fetch.
    file_data: Mapped[bytes | None] = mapped_column(mysql.MEDIUMBLOB(), nullable=True, deferred=True)
    bank_ref: Mapped[str] = mapped_column(String(200), default="")

    order: Mapped["Order"] = relationship("Order", back_populates="receipts")
