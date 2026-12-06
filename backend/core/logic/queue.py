"""Serializes actions so animations don't overlap."""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Optional

ActionCallback = Callable[["object"], Awaitable[None]]


class ActionQueue:
    def __init__(self, handler: ActionCallback, gap: float = 0.7) -> None:
        self.handler = handler
        self.gap = gap
        self._queue: asyncio.Queue = asyncio.Queue()
        self._worker_task: Optional[asyncio.Task] = None

    def start(self) -> None:
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._worker())

    async def enqueue(self, action) -> None:
        self.start()
        await self._queue.put(action)

    async def _worker(self) -> None:
        while True:
            action = await self._queue.get()
            try:
                await self.handler(action)
            except Exception as exc:
                print(f"[queue] handler error: {exc}")
            await asyncio.sleep(self.gap)
            self._queue.task_done()
