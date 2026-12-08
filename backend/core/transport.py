"""WebSocket connection manager."""
from __future__ import annotations

import asyncio
import json
from typing import Any, List, Set

from fastapi import WebSocket

# Un overlay desconectado o colgado no puede acumular conexiones ni frenar el
# resto de la app.
MAX_CLIENTS = 32
SEND_TIMEOUT = 3.0


class Transport:
    def __init__(self) -> None:
        self._clients: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> bool:
        await ws.accept()
        if len(self._clients) >= MAX_CLIENTS:
            try:
                await ws.close(code=1013, reason="demasiados clientes")
            except Exception:
                pass
            return False
        self._clients.add(ws)
        return True

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    @staticmethod
    async def _send(ws: WebSocket, data: str) -> bool:
        try:
            await asyncio.wait_for(ws.send_text(data), timeout=SEND_TIMEOUT)
            return True
        except Exception:
            return False

    async def broadcast(self, payload: Any) -> None:
        clients: List[WebSocket] = list(self._clients)
        if not clients:
            return
        data = json.dumps(payload, ensure_ascii=False)
        # En paralelo y con timeout: un cliente lento ya no demora a los demás.
        results = await asyncio.gather(
            *(self._send(ws, data) for ws in clients), return_exceptions=True
        )
        for ws, result in zip(clients, results):
            if result is not True:
                self._clients.discard(ws)

    @property
    def count(self) -> int:
        return len(self._clients)
