"""Processes raw events: gift mapping, streak dedup, queueing."""
from __future__ import annotations

import time

from ..events import Action, Event


class GiftProcessor:
    def __init__(self, gift_map: dict, queue, transport, window: float = 8.0) -> None:
        self.gift_map = gift_map
        self.queue = queue
        self.transport = transport
        # streak tracking: (user_id, gift) -> (last handled repeat count, last ts)
        self._last: dict = {}
        self._window = window

    def update_map(self, gift_map: dict) -> None:
        self.gift_map = gift_map

    async def handle(self, event: Event) -> None:
        # Always forward raw event to the screen (for joins, comments, likes, etc.)
        await self.transport.broadcast({"type": "event", "event": event.to_dict()})

        if event.kind != "gift":
            return

        gift_name = event.data.get("gift", "")
        action_name = self.gift_map.get(gift_name)
        if not action_name:
            return

        # Streak dedup: TikTok re-sends the same final gift with the same repeat
        # count. Skip exact duplicates seen moments ago, but never swallow a
        # later identical gift from the same user.
        key = (event.user.id, gift_name)
        count = int(event.data.get("count", 1) or 1)
        now = time.time()
        last = self._last.get(key)
        if last is not None and count == last[0] and now - last[1] < self._window:
            return
        self._last[key] = (count, now)

        if len(self._last) > 500:  # keep the tracker from growing forever
            cutoff = now - self._window
            kept = {k: v for k, v in self._last.items() if v[1] >= cutoff}
            if len(kept) > 500:
                # Ráfaga de miles de usuarios distintos: quedarse con los últimos.
                kept = dict(
                    sorted(kept.items(), key=lambda item: item[1][1], reverse=True)[:400]
                )
            self._last = kept

        action = Action(
            name=action_name,
            user=event.user,
            data={"gift": gift_name, "count": count},
        )
        await self.queue.enqueue(action)
