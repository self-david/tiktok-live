"""Emulator adapter: generates fake LIVE events for testing without being live."""
from __future__ import annotations

import asyncio
import random

from ..events import Event, User

FAKE_USERS = [
    ("u1", "María", "https://i.pravatar.cc/100?img=1"),
    ("u2", "Lucas", "https://i.pravatar.cc/100?img=2"),
    ("u3", "Sofi", "https://i.pravatar.cc/100?img=3"),
    ("u4", "Tomás", "https://i.pravatar.cc/100?img=4"),
]

GIFTS = ["Rose", "TikTok", "Galaxy", "Heart", "Donut", "GG"]


class EmulatorAdapter:
    def __init__(self, bus, interval: float = 2.5) -> None:
        self.bus = bus
        self.interval = interval
        self.running = False

    async def run(self) -> None:
        self.running = True
        # Initial burst of joins
        for uid, nick, av in FAKE_USERS:
            await self.bus.publish(Event(kind="join", user=User(id=uid, nickname=nick, avatar=av)))
            await asyncio.sleep(0.3)
        while self.running:
            await asyncio.sleep(self.interval)
            roll = random.random()
            uid, nick, av = random.choice(FAKE_USERS)
            user = User(id=uid, nickname=nick, avatar=av)
            if roll < 0.35:
                await self.bus.publish(Event(kind="gift", user=user, data={"gift": random.choice(GIFTS), "count": 1}))
            elif roll < 0.55:
                await self.bus.publish(Event(kind="comment", user=user, data={"text": random.choice(["hola", "coreografia 1", "vamos!", "🔥"])}))
            elif roll < 0.75:
                await self.bus.publish(Event(kind="like", user=user, data={"count": random.randint(1, 5)}))
            else:
                await self.bus.publish(Event(kind="join", user=user))

    async def stop(self) -> None:
        self.running = False
