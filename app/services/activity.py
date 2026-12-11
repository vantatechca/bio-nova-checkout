"""Records admin actions to the append-only activity log (see app.models.activity_log)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import ActivityLog
from app.repositories import ActivityLogRepository


def log(db: Session, store_id: int, action: str, *, target: str = "", detail: str = "", ip: str = "") -> None:
    ActivityLogRepository(db).add(
        ActivityLog(store_id=store_id, action=action, target=target[:200], detail=detail[:500], ip=ip[:64])
    )
