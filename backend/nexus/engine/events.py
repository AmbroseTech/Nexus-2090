import asyncio
from typing import Any

from nexus.db import Database
from nexus.models import Event
from nexus.security import redact


class EventBus:
    """Events are committed to PostgreSQL first, then subscribers are woken to read them."""

    def __init__(self, db: Database):
        self.db = db
        self._lock = asyncio.Lock()
        self._subs: set[tuple[str | None, asyncio.Event]] = set()

    async def emit(
        self,
        mission_id: str,
        type: str,
        message: str,
        *,
        agent: str | None = None,
        task_id: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> int:
        # Serialised so ids become visible in order and a live stream never skips one.
        async with self._lock:
            async with self.db.session() as s:
                e = Event(
                    mission_id=mission_id,
                    type=type,
                    message=redact(message)[:2000],
                    agent=agent,
                    task_id=task_id,
                    data=redact(data or {}),
                )
                s.add(e)
                await s.commit()
        for mid, ev in list(self._subs):
            if mid is None or mid == mission_id:
                ev.set()
        return e.id

    def subscribe(self, mission_id: str | None) -> tuple[str | None, asyncio.Event]:
        sub = (mission_id, asyncio.Event())
        self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: tuple[str | None, asyncio.Event]) -> None:
        self._subs.discard(sub)
