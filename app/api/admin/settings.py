from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.deps import AdminStore, DbSession, base_url
from app.models.types import utcnow
from app.repositories import OutboxRepository
from app.schemas.checkout import CreateSessionIn, LineItemIn, SessionOut
from app.schemas.settings import StoreSettingsOut, StoreSettingsUpdate
from app.security import client_ip
from app.services import checkout
from app.services import settings as settings_service

router = APIRouter(prefix="/api/admin", tags=["admin: settings"])


@router.get("/settings", response_model=StoreSettingsOut)
def get_settings_view(request: Request, db: DbSession, store: AdminStore):
    deliveries = OutboxRepository(db).recent_webhooks(50, store.id)
    return StoreSettingsOut(
        **store.settings.model_dump(),
        store_id=store.id,
        public_url=base_url(request),
        webhook_log=[
            {
                "id": d.id,
                "at": d.created_at.isoformat(),
                "event": d.event,
                "order": d.order_number,
                "url": d.url,
                "status": d.http_status,
                "error": d.error,
                "attempts": d.attempts,
                "state": d.state,
            }
            for d in deliveries
        ],
    )


@router.put("/settings")
def update_settings(data: StoreSettingsUpdate, request: Request, db: DbSession, store: AdminStore) -> dict[str, bool]:
    settings_service.update_store(db, store, data, ip=client_ip(request))
    return {"ok": True}


@router.post("/settings/rotate-key")
def rotate_key(request: Request, db: DbSession, store: AdminStore) -> dict[str, str]:
    return {"apiKey": settings_service.rotate_api_key(db, store, ip=client_ip(request))}


@router.post("/settings/rotate-webhook-secret")
def rotate_webhook_secret(request: Request, db: DbSession, store: AdminStore) -> dict[str, str]:
    return {"webhookSecret": settings_service.rotate_webhook_secret(db, store, ip=client_ip(request))}


@router.post("/settings/rotate-analytics-key")
def rotate_analytics_key(request: Request, db: DbSession, store: AdminStore) -> dict[str, str]:
    return {"analyticsKey": settings_service.rotate_analytics_key(db, store, ip=client_ip(request))}


@router.post("/test-session", response_model=SessionOut, status_code=201)
def create_test_session(request: Request, db: DbSession, store: AdminStore):
    """A throwaway sample cart so the checkout page can be tried without a connected store."""
    base = base_url(request).rstrip("/")
    session = checkout.create_session(
        db,
        store,
        CreateSessionIn(
            items=[
                LineItemIn(name="Sample T-shirt", unit_amount=2500, quantity=2, description="Size M"),
                LineItemIn(name="Sample Mug", unit_amount=1200, quantity=1),
            ],
            success_url=f"{base}/static/demo/thank-you.html",
            cancel_url=f"{base}/admin",
            external_ref=f"TEST-{int(utcnow().timestamp())}",
        ),
        is_internal=True,  # a synthetic demo cart, not a heuristic case -- always internal, never a real shopper
    )
    return checkout.session_out(session, base)
