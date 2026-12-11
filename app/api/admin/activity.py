from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import DbSession, StoreScope
from app.repositories import ActivityLogRepository
from app.schemas.activity import ActivityLogListOut

router = APIRouter(prefix="/api/admin/activity", tags=["admin: activity"])

MAX_ROWS = 200


@router.get("", response_model=ActivityLogListOut)
def list_activity(db: DbSession, store: StoreScope, offset: int = Query(default=0, ge=0)):
    rows, has_more = ActivityLogRepository(db, store).recent(limit=MAX_ROWS, offset=offset)
    return ActivityLogListOut(data=rows, has_more=has_more)
