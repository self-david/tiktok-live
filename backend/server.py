"""FastAPI server: serves the frontend, WebSocket and HTTP API."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
CONFIG_DIR = ROOT / "config"
GIFTS_PATH = CONFIG_DIR / "gifts.json"

try:
    from .core.bus import EventBus
    from .core.transport import Transport
    from .core.logic.gift_map import load as load_gift_map, save as save_gift_map
    from .core.logic.queue import ActionQueue
    from .core.logic.processor import GiftProcessor
    from .core.adapters.tiktok import TikTokAdapter
except ImportError:
    from core.bus import EventBus
    from core.transport import Transport
    from core.logic.gift_map import load as load_gift_map, save as save_gift_map
    from core.logic.queue import ActionQueue
    from core.logic.processor import GiftProcessor
    from core.adapters.tiktok import TikTokAdapter

bus = EventBus()
transport = Transport()
gift_map = load_gift_map(GIFTS_PATH)


async def _broadcast_action(action) -> None:
    await transport.broadcast({"type": "action", "action": action.to_dict()})


queue = ActionQueue(handler=_broadcast_action)
processor = GiftProcessor(gift_map=gift_map, queue=queue, transport=transport)

# Adapter registry (managed by bot.py / endpoints)
active_adapter = {"obj": None, "task": None, "demo": False}


def create_app() -> FastAPI:
    app = FastAPI(title="TikTok LIVE Bot")

    # Serve frontend static assets
    if (FRONTEND / "static").exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND / "static")), name="static")
    if (FRONTEND / "games").exists():
        app.mount("/games", StaticFiles(directory=str(FRONTEND / "games")), name="games")

    @app.on_event("startup")
    async def startup() -> None:
        queue.start()
        # Forward bus events to processor
        bus.subscribe(processor.handle)
        # Optional auto-demo adapter if requested via env
        import os

        if os.getenv("DEMO", "").lower() in ("1", "true", "yes"):
            await _start_demo()

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(str(FRONTEND / "index.html"))

    @app.get("/admin")
    async def admin() -> FileResponse:
        return FileResponse(str(FRONTEND / "admin.html"))

    @app.get("/api/config")
    async def get_config() -> JSONResponse:
        return JSONResponse({"gifts": gift_map, "clients": transport.count})

    @app.post("/api/config")
    async def set_config(payload: Dict[str, Any]) -> JSONResponse:
        global gift_map
        new_map = payload.get("gifts")
        if isinstance(new_map, dict):
            gift_map = {str(k): str(v) for k, v in new_map.items()}
            save_gift_map(GIFTS_PATH, gift_map)
            processor.update_map(gift_map)
        return JSONResponse({"ok": True, "gifts": gift_map})

    @app.post("/api/emit")
    async def emit(payload: Dict[str, Any]) -> JSONResponse:
        """Inject a synthetic event (used by the emulator panel)."""
        from core.events import Event, User

        kind = payload.get("kind", "gift")
        user_data = payload.get("user") or {}
        user = User(
            id=str(user_data.get("id") or "emulator"),
            nickname=str(user_data.get("nickname") or "Emulator"),
            avatar=user_data.get("avatar"),
        )
        event = Event(kind=kind, user=user, data=payload.get("data") or {})
        await bus.publish(event)
        return JSONResponse({"ok": True})

    @app.post("/api/demo/start")
    async def demo_start() -> JSONResponse:
        await _start_demo()
        return JSONResponse({"ok": True, "running": active_adapter["demo"]})

    @app.post("/api/demo/stop")
    async def demo_stop() -> JSONResponse:
        await _stop_demo()
        return JSONResponse({"ok": True, "running": active_adapter["demo"]})

    @app.post("/api/tiktok/start")
    async def tiktok_start(payload: Dict[str, Any]) -> JSONResponse:
        user = str(payload.get("user") or "").strip()
        if not user:
            return JSONResponse({"ok": False, "error": "missing user"}, status_code=400)
        await _stop_demo()
        api_key = str(payload.get("sign_api_key") or "").strip() or None
        adapter = TikTokAdapter(bus=bus, unique_id=user, sign_api_key=api_key)
        task = asyncio.create_task(adapter.run())
        active_adapter["obj"] = adapter
        active_adapter["task"] = task
        active_adapter["demo"] = False
        return JSONResponse({"ok": True, "running": True, "user": user, "has_key": bool(api_key)})

    @app.post("/api/tiktok/stop")
    async def tiktok_stop() -> JSONResponse:
        await _stop_demo()
        return JSONResponse({"ok": True, "running": False})

    @app.get("/api/tiktok/status")
    async def tiktok_status() -> JSONResponse:
        adapter = active_adapter.get("obj")
        running = active_adapter.get("task") is not None and not active_adapter["task"].done()
        err = getattr(adapter, "last_error", None) if adapter is not None else None
        connected = bool(getattr(adapter, "connected", False)) if adapter is not None else False
        return JSONResponse({"running": running, "connected": connected, "error": err, "demo": active_adapter.get("demo", False)})

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await transport.connect(ws)
        await ws.send_text(json.dumps({"type": "hello", "gifts": gift_map}))
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            transport.disconnect(ws)

    return app


async def _start_demo() -> None:
    if active_adapter["demo"]:
        return
    try:
        from .core.adapters.emulator import EmulatorAdapter
    except ImportError:
        from core.adapters.emulator import EmulatorAdapter

    adapter = EmulatorAdapter(bus=bus)
    task = asyncio.create_task(adapter.run())
    active_adapter["obj"] = adapter
    active_adapter["task"] = task
    active_adapter["demo"] = True


async def _stop_demo() -> None:
    adapter = active_adapter["obj"]
    if adapter is not None:
        await adapter.stop()
    task = active_adapter["task"]
    if task is not None and not task.done():
        task.cancel()
    active_adapter["obj"] = None
    active_adapter["task"] = None
    active_adapter["demo"] = False


app = create_app()
