"""Endpoints used by the customer-facing checkout page. The unguessable session id is the capability."""

from __future__ import annotations

import logging
import secrets
import time

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, Request, Response, UploadFile

from app.api.deps import Config, DbSession, base_url
from app.errors import AppError, BadGateway, BadRequest, NotFound
from app.models import STEPS
from app.models.order_receipt import ALLOWED_MIME_TYPES, MAX_RECEIPT_BYTES, OrderReceipt
from app.models.types import utcnow
from app.repositories import CheckoutEventRepository, OrderRepository
from app.schemas.checkout import CompleteSessionIn, CompleteSessionOut, PublicSessionOut
from app.security import checkout_limiter, client_ip, complete_limiter
from app.services import attribution, checkout, deep2k, payment_attempts
from app.services.visits import VisitContext, record_visit

router = APIRouter(prefix="/api/public", tags=["checkout page"])
log = logging.getLogger(__name__)

VISITOR_COOKIE = "bvid"
VISITOR_COOKIE_MAX_AGE = 365 * 24 * 3600


@router.get("/brand")
def brand(config: Config):
    """Name and logo of the default store, so the admin sign-in page can show them before anyone is signed in."""
    store = config.default_store
    return {"name": store.name, "logo_url": store.settings.logo_url}


@router.get("/sessions/{session_id}", response_model=PublicSessionOut, response_model_by_alias=True)
def view_session(session_id: str, request: Request, response: Response, db: DbSession, config: Config, ref: str = ""):
    session = checkout.get_session(db, session_id)
    order = OrderRepository(db).get(session.order_id) if session.order_id else None
    visitor_id = request.cookies.get(VISITOR_COOKIE, "")
    if not visitor_id:
        visitor_id = secrets.token_hex(16)
        response.set_cookie(
            VISITOR_COOKIE,
            visitor_id,
            max_age=VISITOR_COOKIE_MAX_AGE,
            samesite="lax",
            secure=request.url.scheme == "https",
            path="/",
        )
    if session.status == "open":
        attribution.apply(session, attribution.from_query_params(request.query_params))
        record_visit(
            db,
            config,
            session,
            VisitContext(
                ip=client_ip(request),
                user_agent=request.headers.get("user-agent", ""),
                host=request.headers.get("host", ""),
                referrer=ref,
                visitor_id=visitor_id,
                headers=request.headers,
            ),
        )
    return checkout.public_view(config, session, order)


@router.post("/sessions/{session_id}/complete", response_model=CompleteSessionOut)
def place_order(
    session_id: str,
    data: CompleteSessionIn,
    request: Request,
    background: BackgroundTasks,
    db: DbSession,
    config: Config,
):
    started = time.monotonic()
    complete_limiter.hit(client_ip(request))
    store_id = checkout.get_session(db, session_id).store_id
    try:
        session, order, redirect_url, created = checkout.complete_session(
            db, config, session_id, data, base_url(request), client_ip(request)
        )
    except BadRequest as exc:
        reason = getattr(exc, "reason", None)  # only an actual processor decline carries one; validation errors don't
        if reason is not None:
            payment_attempts.record_outcome(
                store_id=store_id,
                session_id=session_id,
                outcome="declined",
                reason=reason,
                method_id=data.payment_method,
            )
        raise
    except BadGateway as exc:
        payment_attempts.record_outcome(
            store_id=store_id, session_id=session_id, outcome="error", reason=exc.message, method_id=data.payment_method
        )
        raise
    except AppError:
        raise  # e.g. NotFound/Gone (stale or bad session link): not a payment failure, nothing to log here
    except Exception as exc:
        # Anything else -- a bug, a timeout not already wrapped as BadGateway, ... -- would otherwise leave
        # "customer clicked Pay, no order, no trace" with nothing but a traceback in the server's own logs,
        # which is exactly the mystery X8 asks about (two pay clicks that produced no order, cause unknown).
        payment_attempts.record_outcome(
            store_id=store_id,
            session_id=session_id,
            outcome="error",
            reason=f"{type(exc).__name__}: {exc}"[:200],
            method_id=data.payment_method,
        )
        raise
    store_settings = checkout.store_for(config, store_id).settings
    method = next((m for m in store_settings.payment_methods if m.id == order.payment_method_id), None)
    if created and method and method.type == "card":
        # only card payments go through a real charge attempt that could have been declined or retried;
        # recorded after the response is sent so the customer isn't kept waiting on an extra DB connection
        background.add_task(
            payment_attempts.record_outcome,
            store_id=store_id, session_id=session_id, outcome="succeeded", method_id=order.payment_method_id,
        )
    log.info(
        "Order placed session=%s method=%s redirect=%s took %.0fms (before commit)",
        session_id, order.payment_method_id, bool(redirect_url), (time.monotonic() - started) * 1000,
    )
    return CompleteSessionOut(
        order_number=order.number,
        payment_status=order.payment_status,
        payment_instructions="" if order.payment_status == "paid" else order.payment_instructions,
        success_url=checkout.build_success_url(session, order),
        total=order.total,
        discount=order.discount,
        redirect_url=redirect_url,
        payment_method_type=method.type if method else "",
        zelle_email=method.zelle_email if (method and method.type == "zelle") else "",
        cashapp_tag=method.cashapp_tag if (method and method.type == "cashapp") else "",
        crypto_wallet=method.crypto_wallet if (method and method.type == "crypto") else "",
        crypto_symbol=method.crypto_symbol if (method and method.type == "crypto") else "",
        crypto_network=method.crypto_network if (method and method.type == "crypto") else "",
    )


@router.post("/sessions/{session_id}/steps", status_code=204)
def record_step(session_id: str, request: Request, db: DbSession, step: str = Query(...)) -> Response:
    """A checkout-form milestone reached (see ``app.models.STEPS``), for the funnel. Best effort: never blocks."""
    checkout_limiter.hit(client_ip(request))
    if step not in STEPS:
        raise BadRequest("Unknown step")
    session = checkout.get_session(db, session_id)
    if session.status == "open":
        CheckoutEventRepository(db).record(session.store_id, session_id, step)
    return Response(status_code=204)


@router.post("/sessions/{session_id}/deep2k-started", status_code=204)
def deep2k_started(session_id: str, request: Request, db: DbSession, handoff_token: str = Query("")) -> Response:
    """The checkout page read ``#d2k_handoff`` from its own URL and is handing the token over so this (server)
    side can report it -- the fragment never reaches a server on its own, and the signing secret this call
    ultimately uses must never reach browser JS. Best effort: never blocks checkout."""
    checkout_limiter.hit(client_ip(request))
    session = checkout.get_session(db, session_id)
    if session.status == "open":
        deep2k.enqueue_event(
            db, session, "checkout_started",
            handoff_token=handoff_token,
            amount=session.total,
            currency=session.currency,
            once=True,
        )
    return Response(status_code=204)


@router.post("/sessions/{session_id}/payment-receipt", status_code=204)
async def submit_payment_receipt(
    session_id: str,
    db: DbSession,
    request: Request,
    file: UploadFile | None = File(default=None),
    bank_ref: str = Form(default="", max_length=200),
) -> Response:
    """Customer submits Zelle payment evidence (receipt file and/or bank confirmation number).

    Stored against the order for the admin team to review. Never marks the order as paid on its own.
    """
    checkout_limiter.hit(client_ip(request))
    session = checkout.get_session(db, session_id)
    if not session.order_id:
        raise BadRequest("No order placed yet for this session")
    order = OrderRepository(db).get(session.order_id)
    if order is None:
        raise NotFound("Order not found")

    file_data: bytes | None = None
    file_name = ""
    file_type = ""
    file_size = 0

    if file and file.filename:
        ct = (file.content_type or "").lower().split(";")[0].strip()
        if ct not in ALLOWED_MIME_TYPES:
            raise BadRequest("Receipt must be a JPG, PNG or PDF")
        raw = await file.read(MAX_RECEIPT_BYTES + 1)
        if len(raw) > MAX_RECEIPT_BYTES:
            raise BadRequest("Receipt must be 3 MB or smaller")
        file_data = raw
        file_name = (file.filename or "")[:200]
        file_type = ct
        file_size = len(raw)

    if not file_data and not bank_ref.strip():
        raise BadRequest("Please upload a receipt or enter a bank confirmation number")

    db.add(OrderReceipt(
        order_number=order.number,
        file_name=file_name,
        file_type=file_type,
        file_size=file_size,
        file_data=file_data,
        bank_ref=bank_ref.strip()[:200],
    ))
    parts = []
    if bank_ref.strip():
        parts.append(f"bank ref: {bank_ref.strip()[:80]}")
    if file_name:
        parts.append(f"file: {file_name}")
    now = utcnow()
    order.add_event(
        "Payment evidence submitted" + (f" — {', '.join(parts)}" if parts else ""), now
    )
    order.updated_at = now
    return Response(status_code=204)


@router.post("/sessions/{session_id}/deep2k-progress", status_code=204)
def deep2k_progress(
    session_id: str,
    request: Request,
    db: DbSession,
    field: str = Query(""),
    email_present: bool = Query(False),
    phone_present: bool = Query(False),
    name_present: bool = Query(False),
    address_present: bool = Query(False),
    city_present: bool = Query(False),
    postal_present: bool = Query(False),
) -> Response:
    """A checkout-form field was just left; reported as ``checkout_field_progress``. Best effort: never blocks."""
    checkout_limiter.hit(client_ip(request))
    session = checkout.get_session(db, session_id)
    if session.status == "open":
        deep2k.enqueue_event(
            db,
            session,
            "checkout_field_progress",
            field_progress={
                "field": field,
                "email_present": email_present,
                "phone_present": phone_present,
                "name_present": name_present,
                "address_present": address_present,
                "city_present": city_present,
                "postal_present": postal_present,
            },
        )
    return Response(status_code=204)
