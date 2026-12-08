"""Serializes actions so animations don't overlap."""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Optional

ActionCallback = Callable[["object"], Awaitable[None]]
# Una ráfaga de regalos no puede hacer crecer la cola sin techo: se descartan
# los más viejos, que ya no interesan en pantalla.
MAX_PENDING = 40


class ActionQueue:
    def __init__(self, handler: ActionCallback, gap: float = 0.7) -> None:
        self.handler = handler
        self.gap = gap
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=MAX_PENDING)
        self._worker_task: Optional[asyncio.Task] = None

    def start(self) -> None:
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        task = self._worker_task
        self._worker_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def enqueue(self, action) -> None:
        self.start()
        while self._queue.full():
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except asyncio.QueueEmpty:
                break
        try:
            self._queue.put_nowait(action)
        except asyncio.QueueFull:
            pass

    async def _worker(self) -> None:
        while True:
            action = await self._queue.get()
            try:
                await self.handler(action)
            except Exception as exc:
                print(f"[queue] handler error: {exc}")
            await asyncio.sleep(self.gap)
            self._queue.task_done()
