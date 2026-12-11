from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ActivityLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    action: str
    target: str
    detail: str
    ip: str
    created_at: datetime


class ActivityLogListOut(BaseModel):
    data: list[ActivityLogOut]
    has_more: bool = False
