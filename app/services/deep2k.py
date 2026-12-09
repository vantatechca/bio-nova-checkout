"""Checkout-progress reporting to Deep2K (visitor-identity partner; see docs/deep2k.md).

The call to Deep2K is always server-to-server: the signing secret must never reach browser JS. The checkout
page only reads the one-time handoff token from its URL fragment (``#d2k_handoff``, which never reaches a
server on its own) and hands it to us via a small public endpoint; this module does the actual signed call.

This is a KPI feed for a third party, never load-bearing for checkout itself: a disabled (blank secret) or
failing integration must never affect a customer placing an order, so every failure here is swallowed and
left to the retry queue -- nothing here ever raises into a request handler.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
import uuid
from datetime import timedelta

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import CheckoutSession, Deep2kEvent, DeliveryState
from app.models.order import Order
from app.models.types import utcnow
from app.repositories import OutboxRepository
from app.services.http import pooled_client

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10  # matches Deep2K's own documented wait before it treats a call as timed out
RETRY_DELAYS = (timedelta(seconds=30), timedelta(minutes=5), timedelta(minutes=30))  # => up to 4 attempts
NO_RETRY_STATUSES = {400, 401, 409}  # "do not retry, fix the request"

_client = pooled_client(TIMEOUT_SECONDS)


def _sign(secret: str, timestamp: str, body: str) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.{body}".encode(), hashlib.sha256).digest()
    return base64.b64encode(mac).decode()


def enqueue_event(
    db: Session,
    session: CheckoutSession,
    event_type: str,
    *,
    handoff_token: str = "",
    once: bool = False,
    **fields: object,
) -> Deep2kEvent | None:
    """Queues one checkout-progress event for background delivery.

    Returns ``None`` (and queues nothing) when reporting is switched off, or -- with ``once=True`` -- when this
    session has already reported this event type (``checkout_started`` must count at most once per session, or
    the "checkout reach" KPI double-counts a single visit on a page reload).
    """
    settings = get_settings()
    if not settings.deep2k_checkout_secret:
        return None
    outbox = OutboxRepository(db)
    if once and outbox.has_deep2k_event(session.id, event_type):
        return None

    body: dict[str, object] = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "external_checkout_id": session.id,
        "occurred_at": utcnow().isoformat().replace("+00:00", "Z"),
    }
    # Once Deep2K has handed back a checkout_id, later events use that instead of the (one-time) handoff token.
    if session.deep2k_checkout_id:
        body["checkout_id"] = session.deep2k_checkout_id
    elif handoff_token:
        body["handoff_token"] = handoff_token
    body.update({k: v for k, v in fields.items() if v not in (None, "", {})})

    payload = json.dumps(body, separators=(",", ":"))
    event = Deep2kEvent(
        id=body["event_id"],
        session_id=session.id,
        event_type=event_type,
        payload=payload,
        next_attempt_at=utcnow(),
    )
    outbox.add_deep2k_event(event)
    return event


def enqueue_paid_postback(db: Session, order: Order, *, site_id: str = "") -> Deep2kEvent | None:
    """Queues a paid order postback to Deep2K (Section 11.2).

    Called when an order transitions to payment_status=paid. Skipped when the integration is disabled
    (blank secret) or when no d2k_sid was captured for this order (Section 11.3 fallback applies instead).
    Like all Deep2K calls: failures are swallowed and retried, never raised into a request handler.
    """
    settings = get_settings()
    if not settings.deep2k_checkout_secret or not order.deep2k_sid:
        return None
    body: dict[str, object] = {
        "event_id": str(uuid.uuid4()),
        "event_type": "order_paid",
        "d2k_sid": order.deep2k_sid,
        "order_id": order.public_id,
        "amount": order.total,
        "currency": order.currency,
        "paid_at": (order.paid_at or utcnow()).isoformat().replace("+00:00", "Z"),
        "ip": order.order_ip,
    }
    if site_id:
        body["d2k_site"] = site_id
    payload = json.dumps(body, separators=(",", ":"))
    event = Deep2kEvent(
        id=body["event_id"],
        session_id=order.session_id,
        event_type="order_paid",
        payload=payload,
        next_attempt_at=utcnow(),
    )
    OutboxRepository(db).add_deep2k_event(event)
    return event


def attempt_delivery(event: Deep2kEvent, db: Session) -> None:
    """One HTTP attempt; records the outcome and schedules a retry on the row (the caller commits)."""
    settings = get_settings()
    event.attempts += 1
    timestamp = str(int(time.time()))
    signature = _sign(settings.deep2k_checkout_secret, timestamp, event.payload)
    url = settings.deep2k_orders_url if event.event_type == "order_paid" else settings.deep2k_checkout_url
    try:
        response = _client.post(
            url,
            content=event.payload,
            headers={
                "Content-Type": "application/json",
                "X-Deep2k-Timestamp": timestamp,
                "X-Deep2k-Signature": signature,
            },
        )
        event.http_status = response.status_code
        if 200 <= response.status_code < 300:
            # "200 with unattributed: true" is not a failure -- it's still recorded as the event, just unlinked
            # to a store visit on Deep2K's side (e.g. no handoff token was ever available for this session).
            event.state, event.next_attempt_at, event.error = DeliveryState.DELIVERED, None, None
            try:
                checkout_id = response.json().get("checkout_id")
            except ValueError:
                checkout_id = None
            if checkout_id:
                session = db.get(CheckoutSession, event.session_id)
                if session is not None and not session.deep2k_checkout_id:
                    session.deep2k_checkout_id = str(checkout_id)[:200]
            return
        if response.status_code in NO_RETRY_STATUSES:
            event.state, event.next_attempt_at = DeliveryState.FAILED, None
            event.error = f"HTTP {response.status_code}: {response.text[:400]}"
            return
        event.error = f"HTTP {response.status_code}: {response.text[:400]}"
    except httpx.HTTPError as exc:
        event.http_status = None
        event.error = (str(exc) or type(exc).__name__)[:500]

    if event.attempts <= len(RETRY_DELAYS):
        event.state = DeliveryState.PENDING
        event.next_attempt_at = utcnow() + RETRY_DELAYS[event.attempts - 1]
    else:
        event.state, event.next_attempt_at = DeliveryState.FAILED, None
        log.warning("Deep2K event %s (%s) gave up after %d attempts: %s", event.id, event.event_type, event.attempts, event.error)
