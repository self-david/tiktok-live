"""Normalized event types shared by adapters, logic and transport."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class User:
    id: str
    nickname: str
    avatar: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "nickname": self.nickname, "avatar": self.avatar}


@dataclass
class Event:
    kind: str  # join | gift | comment | like | follow | share
    user: User
    data: Dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "user": self.user.to_dict(), "data": self.data, "ts": self.ts}


@dataclass
class Action:
    name: str
    user: User
    data: Dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "user": self.user.to_dict(), "data": self.data, "ts": self.ts}
