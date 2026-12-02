"""Background jobs: insights when a conversation ends or has been quiet for 10 minutes."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import and_, or_, select

from ..clock import now
from ..models import Conversation, ConversationInsight
from . import service

log = logging.getLogger(__name__)


class Jobs:
    def __init__(self, rt, quiet_minutes: int = 10, interval_s: float = 60):
        self.rt, self.quiet, self.interval_s = rt, quiet_minutes, interval_s
        self._tasks: set[asyncio.Task] = set()
        self._loop: asyncio.Task | None = None

    def schedule_insights(self, conversation_id: str) -> asyncio.Task:
        task = asyncio.create_task(self._safe(conversation_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _safe(self, conversation_id: str) -> None:
        try:
            await service.generate(self.rt, conversation_id)
        except Exception:  # noqa: BLE001
            log.exception("insights failed for %s", conversation_id)

    async def sweep(self) -> int:
        cutoff = now() - timedelta(minutes=self.quiet)
        async with self.rt.sessionmaker() as s:
            rows = (await s.execute(
                select(Conversation.id).outerjoin(ConversationInsight, ConversationInsight.conversation_id == Conversation.id)
                .where(Conversation.last_activity_at < cutoff, Conversation.started_at > cutoff - timedelta(days=2),
                       or_(ConversationInsight.generated_at.is_(None),
                           and_(ConversationInsight.generated_at < Conversation.last_activity_at)))
                .limit(50))).scalars().all()
        for cid in rows:
            await self._safe(cid)
        return len(rows)

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self.interval_s)
            try:
                await self.sweep()
            except Exception:  # noqa: BLE001
                log.exception("insights sweep failed")

    def start(self) -> None:
        self._loop = asyncio.create_task(self._run(), name="insights-sweep")

    async def stop(self) -> None:
        if self._loop:
            self._loop.cancel()
        for t in list(self._tasks):
            await asyncio.gather(t, return_exceptions=True)
