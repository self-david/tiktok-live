"""FastAPI server: serves the frontend, WebSocket and HTTP API."""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# Frozen (PyInstaller) builds run from the installed exe; the project layout only
# exists while developing.
FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    ROOT = Path(sys.executable).resolve().parent
    CONFIG_DIR = Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "config"
else:
    ROOT = Path(__file__).resolve().parent.parent
    CONFIG_DIR = ROOT / "config"

FRONTEND = ROOT / "frontend"
GIFTS_PATH = CONFIG_DIR / "gifts.json"
SETTINGS_PATH = CONFIG_DIR / "settings.json"
# Voice models are downloaded on demand and live outside the app bundle.
TTS_MODELS_DIR = Path(
    os.getenv("TIKTOK_TTS_DIR")
    or (Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "models" / "tts")
)
# Stories written by the creator panel (one JSON file per story).
STORIES_DIR = Path(
    os.getenv("TIKTOK_STORIES_DIR")
    or (Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "stories")
)
# Roblox-style videos (script beats) and the asset catalogue.
ROBLOX_DIR = Path(
    os.getenv("TIKTOK_ROBLOX_DIR")
    or (Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "roblox")
)
ASSETS_DIR = Path(
    os.getenv("TIKTOK_ASSETS_DIR")
    or (Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "assets")
)
# Motor de Town integrado en el repositorio (y empaquetado junto al sidecar).
TOWN_ENGINE_DIR = Path(
    os.getenv("TOWN_ENGINE_DIR")
    or (
        str(
            (ROOT.parent / "town-engine")
            if FROZEN and (ROOT.parent / "town-engine" / "make_video.py").exists()
            else (
                (ROOT / "town-engine")
                if FROZEN
                else (ROOT / "town_engine")
            )
        )
    )
)

try:
    from .core.bus import EventBus
    from .core.transport import Transport
    from .core.logic.gift_map import load as load_gift_map, save as save_gift_map
    from .core.logic.settings import (
        MAX_GEMINI_KEYS,
        MAX_GROQ_KEYS,
        load as load_settings,
        merge_gemini_keys,
        merge_groq_keys,
        public_settings,
        save as save_settings,
    )
    from .core.logic.queue import ActionQueue
    from .core.logic.processor import GiftProcessor
    from .core.logic.ai import (
        AIService,
        gemini_model_ids,
        gemini_status,
        groq_model_ids,
        groq_status,
    )
    from .core.logic.tts import TTSService
    from .core.logic.stories import StoryService
    from .core.logic.roblox import RobloxVideoService
    from .core.logic.assets import AssetService
    from .core.adapters.tiktok import TikTokAdapter, TIKTOK_AVAILABLE
    from .core.events import Action, Event, User
except ImportError:
    from core.bus import EventBus
    from core.transport import Transport
    from core.logic.gift_map import load as load_gift_map, save as save_gift_map
    from core.logic.settings import (
        MAX_GEMINI_KEYS,
        MAX_GROQ_KEYS,
        load as load_settings,
        merge_gemini_keys,
        merge_groq_keys,
        public_settings,
        save as save_settings,
    )
    from core.logic.queue import ActionQueue
    from core.logic.processor import GiftProcessor
    from core.logic.ai import (
        AIService,
        gemini_model_ids,
        gemini_status,
        groq_model_ids,
        groq_status,
    )
    from core.logic.tts import TTSService
    from core.logic.stories import StoryService
    from core.logic.roblox import RobloxVideoService
    from core.logic.supertonic import SupertonicModel
    from core.logic.assets import AssetService
    from core.adapters.tiktok import TikTokAdapter, TIKTOK_AVAILABLE
    from core.events import Action, Event, User

bus = EventBus()
transport = Transport()
gift_map = load_gift_map(GIFTS_PATH)
settings = load_settings(SETTINGS_PATH)


async def _broadcast_action(action) -> None:
    await transport.broadcast({"type": "action", "action": action.to_dict()})


queue = ActionQueue(handler=_broadcast_action)
processor = GiftProcessor(gift_map=gift_map, queue=queue, transport=transport)
ai = AIService(transport=transport)
tts = TTSService(models_dir=TTS_MODELS_DIR)
# The Town engine reads the local voice model from models/supertonic (see supertonic.default_model_dir).
supertonic_model = SupertonicModel()
ai.attach_tts(tts)
stories = StoryService(
    stories_dir=STORIES_DIR,
    ai=ai,
    categories_path=CONFIG_DIR / "story-categories.json",
    tts=tts,
)
assets = AssetService(assets_dir=ASSETS_DIR)
roblox = RobloxVideoService(
    videos_dir=ROBLOX_DIR,
    ai=ai,
    town_engine_dir=TOWN_ENGINE_DIR,
    assets=assets,
    templates_path=CONFIG_DIR / "roblox-templates.json",
)

# Adapter registry (managed by bot.py / endpoints)
active_adapter: Dict[str, Any] = {
    "obj": None,
    "task": None,
    "demo": False,
    "user": None,
}

USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,64}$")

# El motor es local y sin login: solo lo pueden usar la app, el overlay y el
# servidor de desarrollo. Cualquier otra página queda afuera aunque conozca el
# puerto, y el chequeo de Host evita el DNS rebinding.
LOCAL_HOSTNAMES = {"127.0.0.1", "localhost", "::1", "tauri.localhost"}
LOCAL_ORIGIN_RE = (
    r"^(https?://(127\.0\.0\.1|localhost|\[::1\]|tauri\.localhost)(:\d+)?"
    r"|tauri://localhost)$"
)


def _host_name(value: str) -> str:
    text = str(value or "").strip().lower()
    if text.startswith("["):
        end = text.find("]")
        return text[1:end] if end != -1 else ""
    if text.count(":") == 1:
        return text.split(":", 1)[0]
    return text


def _local_host(value: str) -> bool:
    return _host_name(value) in LOCAL_HOSTNAMES


def _local_origin(value: str) -> bool:
    try:
        parts = urlsplit(str(value or ""))
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme == "tauri":
        return host == "localhost"
    return parts.scheme in ("http", "https") and host in LOCAL_HOSTNAMES


def _task_running() -> bool:
    task = active_adapter.get("task")
    return task is not None and not task.done()


def _status() -> Dict[str, Any]:
    adapter = active_adapter.get("obj")
    demo_running = bool(active_adapter.get("demo")) and _task_running()
    state = getattr(adapter, "state", "idle")
    if demo_running and state == "idle":
        state = "demo"
    return {
        "running": _task_running(),
        "connected": bool(getattr(adapter, "connected", False)),
        "connecting": state == "connecting",
        "state": state,
        "error": getattr(adapter, "last_error", None),
        "user": active_adapter.get("user") or getattr(adapter, "unique_id", None),
        "room_id": getattr(adapter, "room_id", None),
        "demo": demo_running,
        "clients": transport.count,
    }


def create_app() -> FastAPI:
    app = FastAPI(title="TikTok LIVE Bot")

    # The desktop UI is served by Tauri (http://tauri.localhost or the Vite dev
    # server) and talks to this server on 127.0.0.1:8799, so it is cross-origin.
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=LOCAL_ORIGIN_RE,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def local_only(request, call_next):
        if not _local_host(request.headers.get("host", "")):
            return JSONResponse({"error": "host no permitido"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and not _local_origin(origin):
            return JSONResponse({"error": "origen no permitido"}, status_code=403)
        return await call_next(request)

    # Serve frontend static assets (browser mode only; Tauri ships its own UI)
    if (FRONTEND / "static").exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND / "static")), name="static")
    if (FRONTEND / "games").exists():
        app.mount("/games", StaticFiles(directory=str(FRONTEND / "games")), name="games")

    @app.on_event("startup")
    async def startup() -> None:
        queue.start()
        bus.subscribe(processor.handle)
        ai.update_settings(settings.get("ai"))
        tts.update_settings(settings.get("tts"))
        await ai.start()
        bus.subscribe(ai.handle)
        if os.getenv("DEMO", "").lower() in ("1", "true", "yes"):
            await _start_demo()

    @app.on_event("shutdown")
    async def shutdown() -> None:
        await queue.stop()
        await _stop_adapter()
        await ai.stop()

    @app.get("/")
    async def index():
        path = FRONTEND / "index.html"
        if not path.exists():
            return JSONResponse({"ok": True, "engine": "tiktok-live"}, status_code=200)
        return FileResponse(str(path))

    @app.get("/admin")
    async def admin():
        path = FRONTEND / "admin.html"
        if not path.exists():
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(str(path))

    @app.get("/api/config")
    async def get_config() -> JSONResponse:
        return JSONResponse({"gifts": gift_map, "clients": transport.count})

    @app.post("/api/config")
    async def set_config(payload: Dict[str, Any]) -> JSONResponse:
        global gift_map
        new_map = payload.get("gifts")
        if isinstance(new_map, dict):
            gift_map = {str(k): str(v) for k, v in new_map.items() if str(k).strip()}
            save_gift_map(GIFTS_PATH, gift_map)
            processor.update_map(gift_map)
        return JSONResponse({"ok": True, "gifts": gift_map})

    @app.get("/api/settings")
    async def get_settings() -> JSONResponse:
        # Nunca se devuelve la sign API key, solo si hay una guardada.
        return JSONResponse({"ok": True, "settings": public_settings(settings)})

    @app.post("/api/settings")
    async def set_settings(payload: Dict[str, Any]) -> JSONResponse:
        global settings
        raw = payload.get("settings") if isinstance(payload.get("settings"), dict) else payload
        raw = dict(raw)
        incoming = raw.get("tiktok") if isinstance(raw.get("tiktok"), dict) else {}
        incoming = dict(incoming)
        clear = bool(incoming.pop("clear_sign_api_key", False))
        key = str(incoming.get("sign_api_key") or "").strip()
        if not key and not clear:
            # El campo llega vacío porque la key no se muestra: se conserva.
            key = str(settings.get("tiktok", {}).get("sign_api_key") or "")
        incoming["sign_api_key"] = key
        raw["tiktok"] = incoming
        # Groq keys are never sent back in full: merge keeps the stored secrets.
        ai_in = raw.get("ai")
        if isinstance(ai_in, dict):
            ai_in = dict(ai_in)
            ai_in["groq_keys"] = merge_groq_keys(
                ai_in.get("groq_keys"), settings.get("ai", {}).get("groq_keys")
            )
            ai_in["gemini_keys"] = merge_gemini_keys(
                ai_in.get("gemini_keys"), settings.get("ai", {}).get("gemini_keys")
            )
            raw["ai"] = ai_in
        settings = save_settings(SETTINGS_PATH, raw)
        ai.update_settings(settings.get("ai"))
        tts.update_settings(settings.get("tts"))
        if settings.get("ai", {}).get("enabled"):
            await ai.start()
        await transport.broadcast(
            {"type": "settings", "settings": public_settings(settings)}
        )
        return JSONResponse({"ok": True, "settings": public_settings(settings)})

    @app.get("/api/ai/status")
    async def ai_status() -> JSONResponse:
        return JSONResponse(ai.status())

    @app.get("/api/groq/status")
    async def groq_status_endpoint() -> JSONResponse:
        return JSONResponse({"ok": True, **await asyncio.to_thread(groq_status)})

    @app.post("/api/groq/keys")
    async def groq_add_key(payload: Dict[str, Any]) -> JSONResponse:
        global settings
        name = str(payload.get("name") or "").strip()[:60]
        key = str(payload.get("key") or "").strip()
        if not name:
            return JSONResponse(
                {"ok": False, "error": "Ponele un nombre a la key."}, status_code=400
            )
        if not key:
            return JSONResponse(
                {"ok": False, "error": "Falta la API key de Groq."}, status_code=400
            )
        current = [
            dict(item)
            for item in settings.get("ai", {}).get("groq_keys") or []
            if isinstance(item, dict) and str(item.get("name") or "").lower() != name.lower()
        ]
        if len(current) >= MAX_GROQ_KEYS:
            return JSONResponse(
                {"ok": False, "error": f"Podés guardar hasta {MAX_GROQ_KEYS} keys."},
                status_code=400,
            )
        current.append({"name": name, "key": key})
        ai_settings = dict(settings.get("ai") or {})
        ai_settings["groq_keys"] = current
        settings = save_settings(SETTINGS_PATH, {**settings, "ai": ai_settings})
        ai.update_settings(settings.get("ai"))
        return JSONResponse({"ok": True, "groq": groq_status()})

    @app.delete("/api/groq/keys/{name}")
    async def groq_delete_key(name: str) -> JSONResponse:
        global settings
        clean = str(name or "").strip()
        current = [
            dict(item)
            for item in settings.get("ai", {}).get("groq_keys") or []
            if isinstance(item, dict) and str(item.get("name") or "").lower() != clean.lower()
        ]
        ai_settings = dict(settings.get("ai") or {})
        ai_settings["groq_keys"] = current
        settings = save_settings(SETTINGS_PATH, {**settings, "ai": ai_settings})
        ai.update_settings(settings.get("ai"))
        return JSONResponse({"ok": True, "groq": groq_status()})

    @app.post("/api/groq/test")
    async def groq_test(payload: Dict[str, Any]) -> JSONResponse:
        model = str(payload.get("model") or "").strip()
        if not model:
            models = await asyncio.to_thread(groq_model_ids)
            model = models[0] if models else ""
        if not model:
            return JSONResponse(
                {"ok": False, "error": "Agregá al menos una API key de Groq."}, status_code=400
            )
        sample = str(payload.get("prompt") or "").strip() or (
            "Respondé en una frase corta: ¿qué se cocina hoy en el LIVE?"
        )
        try:
            text = await ai.test({**(settings.get("ai") or {}), "model": model}, sample)
            return JSONResponse({"ok": True, "model": model, "text": text})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)

    @app.get("/api/gemini/status")
    async def gemini_status_endpoint() -> JSONResponse:
        return JSONResponse({"ok": True, **await asyncio.to_thread(gemini_status)})

    @app.post("/api/gemini/keys")
    async def gemini_add_key(payload: Dict[str, Any]) -> JSONResponse:
        global settings
        name = str(payload.get("name") or "").strip()[:60]
        key = str(payload.get("key") or "").strip()
        if not name:
            return JSONResponse(
                {"ok": False, "error": "Ponele un nombre a la key."}, status_code=400
            )
        if not key:
            return JSONResponse(
                {"ok": False, "error": "Falta la API key de Gemini."}, status_code=400
            )
        current = [
            dict(item)
            for item in settings.get("ai", {}).get("gemini_keys") or []
            if isinstance(item, dict) and str(item.get("name") or "").lower() != name.lower()
        ]
        if len(current) >= MAX_GEMINI_KEYS:
            return JSONResponse(
                {"ok": False, "error": f"Podés guardar hasta {MAX_GEMINI_KEYS} keys."},
                status_code=400,
            )
        current.append({"name": name, "key": key})
        ai_settings = dict(settings.get("ai") or {})
        ai_settings["gemini_keys"] = current
        settings = save_settings(SETTINGS_PATH, {**settings, "ai": ai_settings})
        ai.update_settings(settings.get("ai"))
        return JSONResponse({"ok": True, "gemini": gemini_status()})

    @app.delete("/api/gemini/keys/{name}")
    async def gemini_delete_key(name: str) -> JSONResponse:
        global settings
        clean = str(name or "").strip()
        current = [
            dict(item)
            for item in settings.get("ai", {}).get("gemini_keys") or []
            if isinstance(item, dict) and str(item.get("name") or "").lower() != clean.lower()
        ]
        ai_settings = dict(settings.get("ai") or {})
        ai_settings["gemini_keys"] = current
        settings = save_settings(SETTINGS_PATH, {**settings, "ai": ai_settings})
        ai.update_settings(settings.get("ai"))
        return JSONResponse({"ok": True, "gemini": gemini_status()})

    @app.post("/api/gemini/test")
    async def gemini_test(payload: Dict[str, Any]) -> JSONResponse:
        model = str(payload.get("model") or "").strip()
        if not model.startswith("gemini/"):
            models = await asyncio.to_thread(gemini_model_ids)
            model = models[0] if models else ""
        if not model:
            return JSONResponse(
                {"ok": False, "error": "Agregá al menos una API key de Gemini."},
                status_code=400,
            )
        sample = str(payload.get("prompt") or "").strip() or (
            "Respondé en una frase corta: ¿qué se cocina hoy en el LIVE?"
        )
        try:
            text = await ai.test({**(settings.get("ai") or {}), "model": model}, sample)
            return JSONResponse({"ok": True, "model": model, "text": text})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)

    @app.get("/api/ollama/status")
    async def ollama_status(base_url: str | None = None) -> JSONResponse:
        return JSONResponse(await ai.ollama_status(base_url))

    @app.post("/api/ollama/install")
    async def ollama_install() -> JSONResponse:
        """Open the official Ollama download page in the user's browser."""
        await asyncio.to_thread(ai.open_install_page)
        return JSONResponse({"ok": True, "url": "https://ollama.com/download"})

    @app.post("/api/ollama/pull")
    async def ollama_pull(payload: Dict[str, Any]) -> JSONResponse:
        model = str(payload.get("model") or "").strip()
        if not model:
            return JSONResponse({"ok": False, "error": "Falta el modelo"}, status_code=400)
        try:
            return JSONResponse({"ok": True, **ai.start_pull(model)})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.get("/api/ollama/pull/status")
    async def ollama_pull_status() -> JSONResponse:
        return JSONResponse(ai.pull_status())

    @app.post("/api/ollama/test")
    async def ollama_test(payload: Dict[str, Any]) -> JSONResponse:
        raw_ai = payload.get("ai")
        prompt = payload.get("prompt")
        try:
            text = await ai.test(raw_ai, prompt)
            return JSONResponse({"ok": True, "text": text})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)

    @app.get("/api/tts/status")
    async def tts_status() -> JSONResponse:
        return JSONResponse(tts.status())

    @app.post("/api/tts/download")
    async def tts_download(payload: Dict[str, Any]) -> JSONResponse:
        engine = str(payload.get("engine") or "").strip()
        try:
            return JSONResponse({"ok": True, **tts.start_download(engine)})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/tts/test")
    async def tts_test(payload: Dict[str, Any]) -> JSONResponse:
        try:
            result = await tts.test(payload.get("tts"), payload.get("text"))
            return JSONResponse({"ok": True, **result})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)

    @app.get("/api/tts/audio/{name}")
    async def tts_audio(name: str):
        if not re.fullmatch(r"[0-9a-f]{32}\.wav", name):
            return JSONResponse({"error": "not found"}, status_code=404)
        path = tts.cache_dir / name
        if not path.exists():
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(str(path), media_type="audio/wav")

    @app.get("/api/stories/status")
    async def stories_status() -> JSONResponse:
        # status() consulta a Ollama y lee la carpeta: fuera del event loop.
        return JSONResponse(await asyncio.to_thread(stories.status))

    @app.post("/api/stories/categories")
    async def stories_save_categories(payload: Dict[str, Any]) -> JSONResponse:
        try:
            items = await asyncio.to_thread(
                stories.save_categories, payload.get("categories")
            )
            return JSONResponse({"ok": True, "categories": items})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/stories/plan")
    async def stories_plan(payload: Dict[str, Any]) -> JSONResponse:
        """Rellena el panel de nueva historia desde una idea y una duración."""
        try:
            return JSONResponse(await asyncio.to_thread(stories.plan, payload))
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.get("/api/stories/tests")
    async def stories_tests() -> JSONResponse:
        """Catálogo de pruebas del creador, con el último resultado de cada una."""
        return JSONResponse({"ok": True, "tests": await asyncio.to_thread(stories.tests)})

    @app.post("/api/stories/tests/run")
    async def stories_test_run(payload: Dict[str, Any]) -> JSONResponse:
        try:
            result = await asyncio.to_thread(
                stories.run_test, str(payload.get("id") or "")
            )
            return JSONResponse({"ok": True, "result": result})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/stories/create")
    async def stories_create(payload: Dict[str, Any]) -> JSONResponse:
        try:
            return JSONResponse(
                {"ok": True, **(await asyncio.to_thread(stories.start, payload))}
            )
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.get("/api/stories")
    async def stories_list() -> JSONResponse:
        items = await asyncio.to_thread(stories.list)
        return JSONResponse({"ok": True, "items": items})

    @app.post("/api/stories/{story_id}/audio")
    async def stories_audio(story_id: str) -> JSONResponse:
        try:
            return JSONResponse(
                {"ok": True, "audio": await asyncio.to_thread(stories.start_audio, story_id)}
            )
        except FileNotFoundError:
            return JSONResponse(
                {"ok": False, "error": "No encontramos esa historia."}, status_code=404
            )
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.get("/api/stories/audio/{name}")
    async def stories_audio_file(name: str, download: int = 0):
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,90}\.wav", name):
            return JSONResponse({"error": "not found"}, status_code=404)
        path = stories.dir / "audio" / name
        if not path.exists():
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(
            str(path),
            media_type="audio/wav",
            filename=f"{path.stem}.wav" if download else None,
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/stories/{story_id}")
    async def stories_get(story_id: str) -> JSONResponse:
        try:
            story = await asyncio.to_thread(stories.load, story_id)
            audio = await asyncio.to_thread(stories.audio_info, story_id)
            return JSONResponse({**story, "audio": audio})
        except FileNotFoundError:
            return JSONResponse({"error": "no encontrada"}, status_code=404)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.delete("/api/stories/{story_id}")
    async def stories_delete(story_id: str) -> JSONResponse:
        try:
            ok = await asyncio.to_thread(stories.delete, story_id)
            audio = stories.audio_path(story_id)
            if audio.exists():
                audio.unlink()
            return JSONResponse({"ok": ok})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    # ------------------------------------------------------------ Roblox tab
    @app.get("/api/roblox/status")
    async def roblox_status() -> JSONResponse:
        return JSONResponse(await asyncio.to_thread(roblox.status))

    @app.get("/api/roblox/supertonic")
    async def supertonic_voice_status() -> JSONResponse:
        return JSONResponse(await asyncio.to_thread(supertonic_model.status))

    @app.post("/api/roblox/supertonic/download")
    async def supertonic_voice_download() -> JSONResponse:
        try:
            return JSONResponse({"ok": True, **await asyncio.to_thread(supertonic_model.start)})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.get("/api/roblox/templates")
    async def roblox_templates() -> JSONResponse:
        return JSONResponse(
            {"ok": True, "templates": await asyncio.to_thread(roblox.templates)}
        )

    @app.post("/api/roblox/templates")
    async def roblox_save_template(payload: Dict[str, Any]) -> JSONResponse:
        try:
            item = await asyncio.to_thread(roblox.save_template, payload)
            return JSONResponse({"ok": True, "template": item, "templates": roblox.templates()})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.delete("/api/roblox/templates/{template_id}")
    async def roblox_delete_template(template_id: str) -> JSONResponse:
        try:
            ok = await asyncio.to_thread(roblox.delete_template, template_id)
            return JSONResponse({"ok": ok, "templates": roblox.templates()})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/roblox/install-blender")
    async def roblox_install_blender() -> JSONResponse:
        try:
            return JSONResponse({"ok": True, "install": await asyncio.to_thread(roblox.start_blender_install)})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/roblox/start-plan")
    async def roblox_start_plan(payload: Dict[str, Any]) -> JSONResponse:
        try:
            return JSONResponse(await asyncio.to_thread(roblox.start_plan, payload))
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/roblox/plan")
    async def roblox_plan(payload: Dict[str, Any]) -> JSONResponse:
        try:
            return JSONResponse(await asyncio.to_thread(roblox.plan, payload))
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/roblox/create")
    async def roblox_create(payload: Dict[str, Any]) -> JSONResponse:
        try:
            return JSONResponse(await asyncio.to_thread(roblox.create, payload))
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.get("/api/roblox")
    async def roblox_list() -> JSONResponse:
        items = await asyncio.to_thread(roblox.list)
        return JSONResponse({"ok": True, "items": items})

    @app.get("/api/roblox/{video_id}/video")
    async def roblox_video(video_id: str):
        path = roblox.video_file(video_id)
        if not path:
            return JSONResponse({"ok": False, "error": "Todavía no hay video para este guion."}, status_code=404)
        return FileResponse(str(path), media_type="video/mp4", headers={"Cache-Control": "no-store"})

    @app.get("/api/roblox/{video_id}/sheets")
    async def roblox_sheets(video_id: str) -> JSONResponse:
        try:
            return JSONResponse({"ok": True, "sheets": await asyncio.to_thread(roblox.sheets, video_id)})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.get("/api/roblox/{video_id}/sheet/{name}")
    async def roblox_sheet_file(video_id: str, name: str):
        try:
            path = roblox.sheet_file(video_id, name)
            return FileResponse(str(path), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        except FileNotFoundError:
            return JSONResponse({"ok": False, "error": "Hoja no encontrada."}, status_code=404)

    @app.post("/api/roblox/{video_id}/check")
    async def roblox_check(video_id: str, payload: Optional[Dict[str, Any]] = Body(default=None)) -> JSONResponse:
        try:
            body = payload or {}
            res = await asyncio.to_thread(roblox.check_video, video_id, bool(body.get("auto_fix", True)))
            return JSONResponse(res)
        except FileNotFoundError:
            return JSONResponse({"ok": False, "error": "No encontramos ese video."}, status_code=404)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/roblox/{video_id}/render")
    async def roblox_render(video_id: str, payload: Optional[Dict[str, Any]] = Body(default=None)) -> JSONResponse:
        try:
            roblox.load(video_id)
            body = payload or {}
            res = await asyncio.to_thread(
                roblox.start_render,
                video_id,
                quality=str(body.get("quality") or "preview"),
                voice=str(body.get("voice") or ""),
                music_asset_id=str(body.get("music_asset_id") or ""),
                custom_voice_data_url=str(body.get("custom_voice_data_url") or ""),
            )
            return JSONResponse({"ok": True, "render": res})
        except FileNotFoundError:
            return JSONResponse({"ok": False, "error": "No encontramos ese video."}, status_code=404)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/roblox/{video_id}/post")
    async def roblox_post(video_id: str, payload: Optional[Dict[str, Any]] = Body(default=None)) -> JSONResponse:
        try:
            body = payload or {}
            return JSONResponse(await asyncio.to_thread(roblox.run_post, video_id, str(body.get("music_asset_id") or "")))
        except FileNotFoundError:
            return JSONResponse({"ok": False, "error": "No encontramos ese video."}, status_code=404)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.get("/api/roblox/{video_id}")
    async def roblox_get(video_id: str) -> JSONResponse:
        try:
            return JSONResponse(await asyncio.to_thread(roblox.load, video_id))
        except FileNotFoundError:
            return JSONResponse({"ok": False, "error": "No encontramos ese video."}, status_code=404)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/roblox/{video_id}/export")
    async def roblox_export(video_id: str, payload: Dict[str, Any]) -> JSONResponse:
        try:
            result = await asyncio.to_thread(
                roblox.export, video_id, str(payload.get("engine_dir") or "")
            )
            return JSONResponse(result)
        except FileNotFoundError:
            return JSONResponse({"ok": False, "error": "No encontramos ese video."}, status_code=404)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.delete("/api/roblox/{video_id}")
    async def roblox_delete(video_id: str) -> JSONResponse:
        try:
            return JSONResponse({"ok": await asyncio.to_thread(roblox.delete, video_id)})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    # ------------------------------------------------------------ Assets CRUD
    @app.get("/api/assets/file/{name}")
    async def asset_file(name: str):
        try:
            path = assets.file_path(name)
        except FileNotFoundError:
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(str(path), headers={"Cache-Control": "no-store"})

    @app.get("/api/assets")
    async def assets_list(kind: str = "", q: str = "", tag: str = "") -> JSONResponse:
        items = await asyncio.to_thread(assets.list, kind, q, tag)
        return JSONResponse({"ok": True, "items": items, "kinds": ["personaje", "escena", "prop", "sonido", "otro"]})

    @app.get("/api/assets/options")
    async def assets_options() -> JSONResponse:
        root = await asyncio.to_thread(roblox._writable_town_root)
        opts = await asyncio.to_thread(assets.character_options, root)
        ctx = await asyncio.to_thread(assets.catalog_context)
        return JSONResponse({"ok": True, **opts, "catalog": ctx})

    @app.post("/api/assets/character")
    async def assets_create_character(payload: Dict[str, Any]) -> JSONResponse:
        try:
            root = await asyncio.to_thread(roblox._writable_town_root)
            item = await asyncio.to_thread(assets.create_character, payload, root)
            return JSONResponse({"ok": True, "asset": item})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/assets")
    async def assets_create(payload: Dict[str, Any]) -> JSONResponse:
        try:
            item = await asyncio.to_thread(assets.create, payload)
            return JSONResponse({"ok": True, "asset": item})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.put("/api/assets/{asset_id}")
    async def assets_update(asset_id: str, payload: Dict[str, Any]) -> JSONResponse:
        try:
            item = await asyncio.to_thread(assets.update, asset_id, payload)
            return JSONResponse({"ok": True, "asset": item})
        except FileNotFoundError:
            return JSONResponse({"ok": False, "error": "No encontramos ese asset."}, status_code=404)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.delete("/api/assets/{asset_id}")
    async def assets_delete(asset_id: str) -> JSONResponse:
        try:
            return JSONResponse({"ok": await asyncio.to_thread(assets.delete, asset_id)})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/preview")
    async def preview() -> JSONResponse:
        """Broadcast a sample action so the overlay can preview animations/sounds."""
        action = Action(
            name="cheer",
            user=User(id="preview", nickname="Vista previa"),
            data={"gift": "Rose", "count": 1},
        )
        await transport.broadcast({"type": "action", "action": action.to_dict()})
        return JSONResponse({"ok": True})

    @app.post("/api/emit")
    async def emit(payload: Dict[str, Any]) -> JSONResponse:
        """Inject a synthetic event (used by the emulator panel)."""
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
        return JSONResponse({"ok": True, **_status()})

    @app.post("/api/demo/stop")
    async def demo_stop() -> JSONResponse:
        await _stop_adapter()
        return JSONResponse({"ok": True, **_status()})

    @app.post("/api/tiktok/start")
    async def tiktok_start(payload: Dict[str, Any]) -> JSONResponse:
        user = str(payload.get("user") or "").strip().lstrip("@")
        if not user:
            return JSONResponse(
                {"ok": False, "error": "Falta el usuario de TikTok"}, status_code=400
            )
        if not USERNAME_RE.match(user):
            return JSONResponse(
                {"ok": False, "error": "Usuario inválido (solo letras, números, . y _)"},
                status_code=400,
            )
        if not TIKTOK_AVAILABLE:
            return JSONResponse(
                {"ok": False, "error": "TikTokLive no está instalado en el motor"},
                status_code=503,
            )

        key = (
            str(payload.get("sign_api_key") or "").strip()
            or str(settings.get("tiktok", {}).get("sign_api_key") or "").strip()
            or None
        )
        settings["tiktok"]["user"] = user
        if key:
            settings["tiktok"]["sign_api_key"] = key
        save_settings(SETTINGS_PATH, settings)
        await _stop_adapter()
        adapter = TikTokAdapter(bus=bus, unique_id=user, sign_api_key=key)
        active_adapter["obj"] = adapter
        active_adapter["task"] = asyncio.create_task(adapter.run())
        active_adapter["demo"] = False
        active_adapter["user"] = user
        return JSONResponse(
            {"ok": True, **_status(), "has_key": bool(key)},
        )

    @app.post("/api/tiktok/stop")
    async def tiktok_stop() -> JSONResponse:
        await _stop_adapter()
        return JSONResponse({"ok": True, **_status()})

    @app.get("/api/tiktok/status")
    async def tiktok_status() -> JSONResponse:
        return JSONResponse(_status())

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        origin = ws.headers.get("origin")
        if not _local_host(ws.headers.get("host", "")) or (
            origin and not _local_origin(origin)
        ):
            await ws.close(code=1008)
            return
        if not await transport.connect(ws):
            return
        await ws.send_text(
            json.dumps(
                {
                    "type": "hello",
                    "gifts": gift_map,
                    "settings": public_settings(settings),
                }
            )
        )
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            transport.disconnect(ws)
        except Exception:
            transport.disconnect(ws)

    return app


async def _start_demo() -> None:
    if active_adapter.get("demo") and _task_running():
        return
    try:
        from .core.adapters.emulator import EmulatorAdapter
    except ImportError:
        from core.adapters.emulator import EmulatorAdapter

    await _stop_adapter()
    adapter = EmulatorAdapter(bus=bus)
    active_adapter["obj"] = adapter
    active_adapter["task"] = asyncio.create_task(adapter.run())
    active_adapter["demo"] = True
    active_adapter["user"] = None


async def _stop_adapter() -> None:
    adapter = active_adapter.get("obj")
    task = active_adapter.get("task")
    active_adapter["obj"] = None
    active_adapter["task"] = None
    active_adapter["demo"] = False
    active_adapter["user"] = None
    if adapter is not None:
        try:
            await adapter.stop()
        except Exception as exc:  # never block the endpoint on a bad shutdown
            print(f"[server] adapter stop error: {exc}")
    if task is not None and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            pass


app = create_app()
