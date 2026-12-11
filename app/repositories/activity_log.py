from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ActivityLog


class ActivityLogRepository:
    def __init__(self, db: Session, store_id: int | None = None) -> None:
        self.db = db
        self.store_id = store_id  # None = every store

    def add(self, entry: ActivityLog) -> None:
        self.db.add(entry)

    def recent(self, limit: int = 100, offset: int = 0) -> tuple[list[ActivityLog], bool]:
        stmt = select(ActivityLog)
        if self.store_id is not None:
            stmt = stmt.where(ActivityLog.store_id == self.store_id)
        stmt = stmt.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).offset(offset).limit(limit + 1)
        rows = list(self.db.scalars(stmt))
        return rows[:limit], len(rows) > limit
