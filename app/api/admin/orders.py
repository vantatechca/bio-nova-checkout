from __future__ import annotations

import csv
import io
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from app.api.deps import Config, DbSession, StoreScope
from app.errors import NotFound
from app.models.order_receipt import OrderReceipt
from app.repositories import OrderRepository
from app.schemas.orders import OrderDeleteIn, OrderListOut, OrderOut, OrderUpdateIn
from app.security import client_ip
from app.services import orders

router = APIRouter(prefix="/api/admin/orders", tags=["admin: orders"])

MAX_ROWS = 500
EXPORT_ROWS = 10000
EXPORT_COLUMNS = (
    "number",
    "created_at",
    "paid_at",
    "status",
    "payment_status",
    "total",
    "currency",
    "email",
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "click_provider",
    "click_id",
)


@router.get("", response_model=OrderListOut)
def list_orders(
    db: DbSession,
    store: StoreScope,
    tab: Literal["pending", "paid", "failed"] | None = None,
    status: Literal["pending", "processing", "shipped", "completed", "cancelled", "refunded"] | None = None,
    q: str = Query(default="", max_length=100),
):
    rows, has_more = OrderRepository(db, store).list(tab=tab, status=status, search=q.strip(), limit=MAX_ROWS)
    return OrderListOut(data=rows, has_more=has_more)


@router.get("/export")
def export_orders(db: DbSession, store: StoreScope) -> Response:
    """A CSV of orders (current store filter), including attribution, for spreadsheets / ad platforms."""
    rows, _ = OrderRepository(db, store).list(limit=EXPORT_ROWS)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(EXPORT_COLUMNS)
    for o in rows:
        writer.writerow(
            [
                o.number,
                o.created_at.isoformat(),
                o.paid_at.isoformat() if o.paid_at else "",
                o.status,
                o.payment_status,
                o.total,
                o.currency,
                o.customer_email,
                o.utm_source,
                o.utm_medium,
                o.utm_campaign,
                o.click_provider,
                o.click_id,
            ]
        )
    return Response(
        buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=orders.csv"},
    )


@router.get("/{key}", response_model=OrderOut)
def get_order(key: str, db: DbSession, store: StoreScope):
    return orders.get_order(db, key, store)


@router.patch("/{key}", response_model=OrderOut)
def update_order(key: str, data: OrderUpdateIn, request: Request, db: DbSession, config: Config, store: StoreScope):
    return orders.update_order(db, config, key, data, store, ip=client_ip(request))


@router.delete("/{key}", status_code=204)
def delete_order(key: str, data: OrderDeleteIn, request: Request, db: DbSession, store: StoreScope) -> Response:
    """Permanently deletes an order and every record tied to it. Gated by a typed confirmation password,
    on top of the admin auth already required to reach this endpoint -- meant for clearing out test orders."""
    orders.delete_order(db, key, store, data.password, ip=client_ip(request))
    return Response(status_code=204)


@router.get("/{key}/receipt/{receipt_id}")
def download_receipt(key: str, receipt_id: int, db: DbSession, store: StoreScope) -> Response:
    """Download a Zelle payment receipt file submitted by the customer."""
    order = orders.get_order(db, key, store)
    receipt = db.get(OrderReceipt, receipt_id)
    if receipt is None or receipt.order_number != order.number:
        raise NotFound("Receipt not found")
    if not receipt.file_data:
        raise NotFound("No file for this receipt")
    name = receipt.file_name or "receipt"
    return Response(
        content=receipt.file_data,
        media_type=receipt.file_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
