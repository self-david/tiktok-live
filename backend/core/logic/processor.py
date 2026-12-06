"""Processes raw events: gift mapping, streak dedup, queueing."""
from __future__ import annotations

from ..events import Action, Event


class GiftProcessor:
    def __init__(self, gift_map: dict, queue, transport) -> None:
        self.gift_map = gift_map
        self.queue = queue
        self.transport = transport
        # streak tracking: (user_id, gift) -> last handled repeat count
        self._last: dict = {}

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

        # Streak dedup: if the same user sends the same gift again with a higher
        # repeat count than we already handled, treat as new; otherwise skip.
        key = (event.user.id, gift_name)
        count = int(event.data.get("count", 1) or 1)
        last = self._last.get(key)
        # Skip only exact duplicate finals; a different count is a new streak.
        if last is not None and count == last:
            return
        self._last[key] = count
        # reset tracker after a quiet period handled by time; simple reset on new gift name
        action = Action(name=action_name, user=event.user, data={"gift": gift_name, "count": count})
        await self.queue.enqueue(action)


