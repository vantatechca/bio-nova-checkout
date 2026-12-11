from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import Text200


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    sku: str
    description: str
    image: str
    unit_amount: int
    compare_at_amount: int
    quantity: int


class OrderEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    at: datetime
    text: str


class OrderReceiptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    submitted_at: datetime
    file_name: str
    file_type: str
    file_size: int
    bank_ref: str


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    number: int
    store_id: int
    session_id: str
    external_ref: str
    status: str
    payment_status: str
    payment_method: dict
    payment_instructions: str
    payment_reference: str
    items: list[OrderItemOut]
    currency: str
    subtotal: int
    shipping: int
    tax: int
    discount: int
    total: int
    customer: dict
    shipping_address: dict
    tracking_number: str
    notes: str
    utm_source: str
    utm_medium: str
    utm_campaign: str
    utm_content: str
    utm_term: str
    click_provider: str
    click_id: str
    first_touch: dict
    deep2k_anonymous_id: str
    deep2k_session_id: str
    landing_path: str
    order_ip: str
    order_country: str
    risk_flags: dict
    metadata: dict = Field(validation_alias="meta")
    paid_at: datetime | None
    pending_since: datetime | None
    receipts: list[OrderReceiptOut]
    history: list[OrderEventOut]
    created_at: datetime
    updated_at: datetime


class OrderListOut(BaseModel):
    data: list[OrderOut]
    has_more: bool = False


class OrderDeleteIn(BaseModel):
    password: str = Field(max_length=200)


class OrderUpdateIn(BaseModel):
    """Partial update. Fields that are omitted are left untouched."""

    status: Literal["pending", "processing", "shipped", "completed", "cancelled", "refunded"] | None = None
    payment_status: Literal["pending", "paid", "failed", "refunded"] | None = None
    payment_reference: Text200 | None = None
    tracking_number: Text200 | None = None
    notes: str | None = Field(default=None, max_length=5000)
    notify: bool = True  # False = don't email the customer about this change
