"""Admin API. Everything except ``/login`` requires a valid admin token."""

from fastapi import APIRouter

from app.api.admin import activity, auth, card, email, orders, panels, reports, sessions, settings, shopify, stores
from app.api.deps import AdminAuth

router = APIRouter()
router.include_router(auth.router)  # public: it issues the token

protected = APIRouter(dependencies=[AdminAuth])
for module in (orders, reports, email, settings, shopify, card, stores, panels, sessions, activity):
    protected.include_router(module.router)
router.include_router(protected)
