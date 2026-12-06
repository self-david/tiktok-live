"""Tiny async event bus."""
from __future__ import annotations

from typing import Awaitable, Callable, List

Handler = Callable[["object"], Awaitable[None]]


class EventBus:
    def __init__(self) -> None:
        self._subs: List[Handler] = []

    def subscribe(self, handler: Handler) -> None:
        self._subs.append(handler)

    async def publish(self, event: object) -> None:
        for handler in list(self._subs):
            try:
                await handler(event)
            except Exception as exc:  # never let one handler kill the bus
                print(f"[bus] handler error: {exc}")
