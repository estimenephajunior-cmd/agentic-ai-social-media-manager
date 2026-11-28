from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class AgentActivityItem(BaseModel):
    id: int
    agent_id: int
    action_type: str
    target_id: str | None = None
    created_at: datetime

