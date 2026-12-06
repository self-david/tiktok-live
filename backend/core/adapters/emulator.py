"""Emulator adapter: generates fake LIVE events for testing without being live."""
from __future__ import annotations

import asyncio
import random
from urllib.parse import quote

from ..events import Event, User


def _avatar(initials: str, hue: int) -> str:
    """Avatar local (SVG en data URI): el demo no depende de internet."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128">'
        f'<rect width="128" height="128" rx="64" fill="hsl({hue},62%,46%)"/>'
        '<text x="64" y="64" fill="#ffffff" font-family="sans-serif" font-size="54" '
        'font-weight="600" text-anchor="middle" dominant-baseline="central">'
        f"{initials}</text></svg>"
    )
    return "data:image/svg+xml;charset=utf-8," + quote(svg)


FAKE_USERS = [
    ("u1", "María", _avatar("M", 330)),
    ("u2", "Lucas", _avatar("L", 210)),
    ("u3", "Sofi", _avatar("S", 145)),
    ("u4", "Tomás", _avatar("T", 35)),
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
