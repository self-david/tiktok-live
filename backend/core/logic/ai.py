"""Local Ollama integration: status, model pulls and LIVE replies.

The service is deliberately local-only. It talks to the Ollama HTTP API on
127.0.0.1 (configurable) and never sends the stream data to a cloud provider.
Generation happens on a single background worker with a queue and a cooldown so
a busy chat cannot spawn hundreds of simultaneous requests.
"""
from __future__ import annotations

import ast
import asyncio
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from .settings import (
        DEFAULT_AI,
        mask_key,
        normalize_ai,
        normalize_gemini_keys,
        normalize_groq_keys,
    )
except ImportError:  # PyInstaller / direct script mode
    from core.logic.settings import (
        DEFAULT_AI,
        mask_key,
        normalize_ai,
        normalize_gemini_keys,
        normalize_groq_keys,
    )


OLLAMA_INSTALL_URL = "https://ollama.com/download"

# Groq is a cloud provider. Models from it use the "groq/" prefix inside the
# same model pickers as Ollama, so every tab can offer both without changes.
GROQ_PREFIX = "groq/"
GROQ_API_URL = "https://api.groq.com/openai/v1"
GROQ_MODELS_TTL = 600.0
GROQ_FALLBACK_MODELS: Tuple[str, ...] = (
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "openai/gpt-oss-120b",
    "qwen/qwen3-32b",
)

_groq_lock = threading.Lock()
_groq_entries: List[Dict[str, str]] = []
_groq_cursor = 0
_groq_cache: Dict[str, Any] = {"at": 0.0, "models": []}
# A key that just failed (rate limit, revoked) rests a minute before retrying,
# so every request does not hit a dead key first.
_groq_cooldown: Dict[int, float] = {}
GROQ_KEY_COOLDOWN = 60.0


class _GroqKeyError(Exception):
    """This key is rate limited, rejected or the request failed for it."""


def is_groq_model(model: Any) -> bool:
    return str(model or "").strip().lower().startswith(GROQ_PREFIX)


def _groq_id(model: Any) -> str:
    text = str(model or "").strip()
    return text[len(GROQ_PREFIX):].strip() if is_groq_model(text) else text


def set_groq_keys(raw: Any) -> None:
    """Publish the configured keys to every AI caller (thread-safe)."""
    global _groq_entries, _groq_cursor
    entries = normalize_groq_keys(raw)
    with _groq_lock:
        # Saving unrelated settings must not throw away the model list cache.
        if entries != _groq_entries:
            _groq_entries = entries
            _groq_cursor = 0
            _groq_cache["at"] = 0.0
            _groq_cache["models"] = []
            valid = {hash(item["key"]) for item in entries}
            for key in list(_groq_cooldown):
                if key not in valid:
                    _groq_cooldown.pop(key, None)


def groq_entries() -> List[Dict[str, str]]:
    with _groq_lock:
        return [dict(item) for item in _groq_entries]


def _groq_candidates() -> List[Dict[str, str]]:
    """Keys in round-robin order, so load is spread across all of them."""
    global _groq_cursor
    with _groq_lock:
        entries = [dict(item) for item in _groq_entries]
        if not entries:
            raise RuntimeError(
                "No hay API keys de Groq. Agregá una en Ajustes · Groq (API)."
            )
        now = time.time()
        ready = [
            item
            for item in entries
            if float(_groq_cooldown.get(hash(item["key"]), 0.0)) <= now
        ]
        # If every key is resting, try them all once instead of failing.
        pool = ready or entries
        start = _groq_cursor % len(pool)
        _groq_cursor = (start + 1) % len(pool)
    return [pool[(start + index) % len(pool)] for index in range(len(pool))]


def _rest_groq_key(key: str) -> None:
    with _groq_lock:
        _groq_cooldown[hash(key)] = time.time() + GROQ_KEY_COOLDOWN


def _groq_http(
    path: str,
    key: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    url = GROQ_API_URL + path
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "TikTokLiveBot/1.0",
        },
        method="GET" if data is None else "POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = str(json.loads(exc.read().decode("utf-8")).get("error", {}).get("message") or "")
        except Exception:
            detail = ""
        message = f"Groq respondió {exc.code}: {detail or exc.reason}"
        if exc.code in (401, 403, 408, 409, 429) or exc.code >= 500:
            raise _GroqKeyError(message) from exc
        raise RuntimeError(message) from exc
    except urllib.error.URLError as exc:
        # A dead network is not a key problem: other keys would fail the same way.
        raise RuntimeError(f"Sin conexión con Groq: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Groq devolvió una respuesta inválida.") from exc


def _fetch_groq_models(entries: List[Dict[str, str]]) -> List[str]:
    for entry in entries:
        try:
            data = _groq_http("/models", entry["key"], timeout=5.0)
        except Exception:
            continue
        names = []
        for item in data.get("data") or []:
            if not isinstance(item, dict) or item.get("active") is False:
                continue
            name = str(item.get("id") or "").strip()
            low = name.lower()
            if not name or any(word in low for word in ("whisper", "tts", "playai", "guard")):
                continue
            if name not in names:
                names.append(name)
        if names:
            return sorted(names)
    return []


def groq_model_ids() -> List[str]:
    """Groq models ready for the pickers, prefixed with `groq/`.

    The list comes from the Groq API and is cached; when the request fails the
    known chat models are offered so the selector is never empty.
    """
    entries = groq_entries()
    if not entries:
        return []
    now = time.time()
    with _groq_lock:
        cached = list(_groq_cache["models"])
        fresh = now - float(_groq_cache["at"] or 0.0) < GROQ_MODELS_TTL
    if cached and fresh:
        return cached
    names = _fetch_groq_models(entries) or list(GROQ_FALLBACK_MODELS)
    models = [GROQ_PREFIX + name for name in names]
    with _groq_lock:
        _groq_cache["at"] = now
        _groq_cache["models"] = models
    return models


def groq_status() -> Dict[str, Any]:
    entries = groq_entries()
    return {
        "configured": bool(entries),
        "keys": [{"name": item["name"], "masked": mask_key(item["key"])} for item in entries],
        "models": groq_model_ids(),
    }


def _groq_complete(
    model: str,
    messages: List[Dict[str, str]],
    *,
    timeout: float,
    max_tokens: int,
    temperature: float,
    json_mode: bool = False,
) -> str:
    """One completion, rotating keys until one accepts the request."""
    errors: List[str] = []
    for entry in _groq_candidates():
        payload: Dict[str, Any] = {
            "model": _groq_id(model),
            "messages": messages,
            "stream": False,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            data = _groq_http("/chat/completions", entry["key"], payload, timeout)
        except _GroqKeyError as exc:
            errors.append(f'{entry["name"]}: {exc}')
            _rest_groq_key(entry["key"])
            continue
        choices = data.get("choices") or []
        message = (choices[0].get("message") if choices else {}) or {}
        return str((message.get("content") if isinstance(message, dict) else "") or "")
    detail = "; ".join(errors[-4:]) or "sin detalle"
    raise RuntimeError(f"Groq falló con todas las keys configuradas: {detail}")


def _groq_chat_json(
    model: str,
    system: str,
    user: str,
    *,
    timeout: float,
    max_tokens: int,
    temperature: float,
    attempts: int,
) -> Dict[str, Any]:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    predict = max(64, int(max_tokens))
    last_error: Optional[Exception] = None
    for attempt in range(max(1, attempts)):
        content = _groq_complete(
            model,
            messages,
            timeout=timeout,
            max_tokens=predict,
            temperature=temperature,
            json_mode=True,
        )
        try:
            return json_object(content)
        except RuntimeError as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                break
            messages = messages + [
                {"role": "assistant", "content": str(content or "")[:4000]},
                {"role": "user", "content": JSON_RETRY_NOTE},
            ]
            predict = min(8000, max(predict + 400, int(predict * 1.5)))
            time.sleep(0.5)
    raise RuntimeError(f"{last_error} (reintentos agotados en Groq)")


# Gemini is a cloud provider as well: the "gemini/" prefix keeps it inside the
# same model fields, so every tab offers it once a key is configured.
GEMINI_PREFIX = "gemini/"
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODELS_TTL = 600.0
GEMINI_FALLBACK_MODELS: Tuple[str, ...] = (
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
)

_gemini_lock = threading.Lock()
_gemini_entries: List[Dict[str, str]] = []
_gemini_cursor = 0
_gemini_cache: Dict[str, Any] = {"at": 0.0, "models": []}
_gemini_cooldown: Dict[int, float] = {}
GEMINI_KEY_COOLDOWN = 60.0
# Modelos que rechazan `systemInstruction`; se les manda el prompt como texto.
_gemini_no_system: set = set()


class _GeminiKeyError(Exception):
    """This key is invalid, out of quota or the request failed for it."""


def is_gemini_model(model: Any) -> bool:
    return str(model or "").strip().lower().startswith(GEMINI_PREFIX)


def _gemini_id(model: Any) -> str:
    text = str(model or "").strip()
    return text[len(GEMINI_PREFIX):].strip() if is_gemini_model(text) else text


def set_gemini_keys(raw: Any) -> None:
    """Publish the configured keys to every AI caller (thread-safe)."""
    global _gemini_entries, _gemini_cursor
    entries = normalize_gemini_keys(raw)
    with _gemini_lock:
        if entries != _gemini_entries:
            _gemini_entries = entries
            _gemini_cursor = 0
            _gemini_cache["at"] = 0.0
            _gemini_cache["models"] = []
            valid = {hash(item["key"]) for item in entries}
            for key in list(_gemini_cooldown):
                if key not in valid:
                    _gemini_cooldown.pop(key, None)


def gemini_entries() -> List[Dict[str, str]]:
    with _gemini_lock:
        return [dict(item) for item in _gemini_entries]


def _gemini_candidates() -> List[Dict[str, str]]:
    """Keys in round-robin order, so load is spread across all of them."""
    global _gemini_cursor
    with _gemini_lock:
        entries = [dict(item) for item in _gemini_entries]
        if not entries:
            raise RuntimeError(
                "No hay API keys de Gemini. Agregá una en Ajustes · Gemini (API)."
            )
        now = time.time()
        ready = [
            item
            for item in entries
            if float(_gemini_cooldown.get(hash(item["key"]), 0.0)) <= now
        ]
        pool = ready or entries
        start = _gemini_cursor % len(pool)
        _gemini_cursor = (start + 1) % len(pool)
    return [pool[(start + index) % len(pool)] for index in range(len(pool))]


def _rest_gemini_key(key: str) -> None:
    with _gemini_lock:
        _gemini_cooldown[hash(key)] = time.time() + GEMINI_KEY_COOLDOWN


def _gemini_http(
    path: str,
    key: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    url = GEMINI_API_URL + path
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "x-goog-api-key": key,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "TikTokLiveBot/1.0",
        },
        method="GET" if data is None else "POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            error = json.loads(exc.read().decode("utf-8")).get("error") or {}
            detail = str(error.get("message") or "")
        except Exception:
            detail = ""
        message = f"Gemini respondió {exc.code}: {detail or exc.reason}"
        invalid = "api key not valid" in detail.lower() or "api_key_invalid" in detail.lower()
        if invalid or exc.code in (401, 403, 408, 409, 429) or exc.code >= 500:
            raise _GeminiKeyError(message) from exc
        raise RuntimeError(message) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Sin conexión con Gemini: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Gemini devolvió una respuesta inválida.") from exc


def _fetch_gemini_models(entries: List[Dict[str, str]]) -> List[str]:
    for entry in entries:
        try:
            data = _gemini_http("/models?pageSize=100", entry["key"], timeout=6.0)
        except Exception:
            continue
        names = []
        for item in data.get("models") or []:
            if not isinstance(item, dict):
                continue
            methods = item.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            name = str(item.get("name") or "").strip()
            if name.startswith("models/"):
                name = name[len("models/"):]
            low = name.lower()
            # Solo modelos de texto con nombre `gemini-*`: la lista también trae
            # experimental models internos (antigravity, learnlm) que rechazan
            # el prompt de sistema y no sirven para el co-host.
            if not name or not low.startswith("gemini"):
                continue
            if name not in names:
                names.append(name)
        if names:
            order = {name: pos for pos, name in enumerate(GEMINI_FALLBACK_MODELS)}
            return sorted(names, key=lambda name: (order.get(name, len(order)), name.lower()))
    return []


def gemini_model_ids() -> List[str]:
    """Gemini models ready for the pickers, prefixed with `gemini/`."""
    entries = gemini_entries()
    if not entries:
        return []
    now = time.time()
    with _gemini_lock:
        cached = list(_gemini_cache["models"])
        fresh = now - float(_gemini_cache["at"] or 0.0) < GEMINI_MODELS_TTL
    if cached and fresh:
        return cached
    names = _fetch_gemini_models(entries) or list(GEMINI_FALLBACK_MODELS)
    models = [GEMINI_PREFIX + name for name in names]
    with _gemini_lock:
        _gemini_cache["at"] = now
        _gemini_cache["models"] = models
    return models


def gemini_status() -> Dict[str, Any]:
    entries = gemini_entries()
    return {
        "configured": bool(entries),
        "keys": [{"name": item["name"], "masked": mask_key(item["key"])} for item in entries],
        "models": gemini_model_ids(),
    }


def _inlines_system(message: str) -> bool:
    low = message.lower()
    return "developer instruction" in low or "system instruction" in low


def _without_system(payload: Dict[str, Any], system: str) -> Dict[str, Any]:
    """Same request, but the system prompt goes as text in the first turn."""
    data = dict(payload)
    data.pop("systemInstruction", None)
    contents = [dict(item) for item in payload.get("contents") or []]
    if system:
        if contents and contents[0].get("role") == "user":
            parts = [dict(part) for part in contents[0].get("parts") or []]
            parts.insert(0, {"text": system + "\n\n"})
            contents[0] = {**contents[0], "parts": parts}
        else:
            contents.insert(0, {"role": "user", "parts": [{"text": system}]})
    data["contents"] = contents
    return data


def _gemini_text(data: Dict[str, Any]) -> str:
    candidates = data.get("candidates") or []
    content = (candidates[0].get("content") if candidates else {}) or {}
    parts = content.get("parts") if isinstance(content, dict) else []
    text = "".join(
        str(part.get("text") or "") for part in (parts or []) if isinstance(part, dict)
    ).strip()
    if not text:
        blocked = str((data.get("promptFeedback") or {}).get("blockReason") or "")
        if blocked:
            raise RuntimeError(f"Gemini bloqueó la respuesta ({blocked}).")
    return text


def _gemini_complete(
    model: str,
    messages: List[Dict[str, str]],
    *,
    timeout: float,
    max_tokens: int,
    temperature: float,
    json_mode: bool = False,
) -> str:
    """One completion, rotating keys until one accepts the request."""
    system = "\n\n".join(
        str(message.get("content") or "")
        for message in messages
        if message.get("role") == "system"
    ).strip()
    contents = []
    for message in messages:
        role = str(message.get("role") or "user")
        if role == "system":
            continue
        contents.append(
            {
                "role": "model" if role == "assistant" else "user",
                "parts": [{"text": str(message.get("content") or "")}],
            }
        )
    generation: Dict[str, Any] = {
        "temperature": temperature,
        "maxOutputTokens": max(64, int(max_tokens)),
    }
    if json_mode:
        generation["responseMimeType"] = "application/json"
    payload: Dict[str, Any] = {
        "contents": contents or [{"role": "user", "parts": [{"text": ""}]}],
        "generationConfig": generation,
    }
    model_id = _gemini_id(model)
    if system and model_id not in _gemini_no_system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    elif system:
        payload = _without_system(payload, system)
    errors: List[str] = []
    for entry in _gemini_candidates():
        try:
            try:
                data = _gemini_http(
                    f"/models/{model_id}:generateContent",
                    entry["key"],
                    payload,
                    timeout,
                )
            except RuntimeError as exc:
                # Algunos modelos no aceptan el prompt de sistema: se repite
                # una vez con el prompt como texto, y se recuerda el modelo.
                if "systemInstruction" not in payload or not _inlines_system(str(exc)):
                    raise
                _gemini_no_system.add(model_id)
                payload = _without_system(payload, system)
                data = _gemini_http(
                    f"/models/{model_id}:generateContent",
                    entry["key"],
                    payload,
                    timeout,
                )
        except _GeminiKeyError as exc:
            errors.append(f'{entry["name"]}: {exc}')
            _rest_gemini_key(entry["key"])
            continue
        return _gemini_text(data)
    detail = "; ".join(errors[-4:]) or "sin detalle"
    raise RuntimeError(f"Gemini falló con todas las keys configuradas: {detail}")


def _gemini_chat_json(
    model: str,
    system: str,
    user: str,
    *,
    timeout: float,
    max_tokens: int,
    temperature: float,
    attempts: int,
) -> Dict[str, Any]:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    predict = max(64, int(max_tokens))
    last_error: Optional[Exception] = None
    for attempt in range(max(1, attempts)):
        content = _gemini_complete(
            model,
            messages,
            timeout=timeout,
            max_tokens=predict,
            temperature=temperature,
            json_mode=True,
        )
        try:
            return json_object(content)
        except RuntimeError as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                break
            messages = messages + [
                {"role": "assistant", "content": str(content or "")[:4000]},
                {"role": "user", "content": JSON_RETRY_NOTE},
            ]
            predict = min(8000, max(predict + 400, int(predict * 1.5)))
            time.sleep(0.5)
    raise RuntimeError(f"{last_error} (reintentos agotados en Gemini)")


def resolve_model(provider: Any, model: Any) -> str:
    """Model name for the chosen provider; a prefix already present wins."""
    text = str(model or "").strip()
    if is_groq_model(text) or is_gemini_model(text):
        return text
    key = str(provider or "local").strip().lower()
    if key == "groq":
        if text and ":" not in text and "/" not in text:
            return GROQ_PREFIX + text
        return GROQ_PREFIX + GROQ_FALLBACK_MODELS[0]
    if key == "gemini":
        if text.lower().startswith("gemini"):
            return GEMINI_PREFIX + text
        return GEMINI_PREFIX + GEMINI_FALLBACK_MODELS[0]
    return text


PROVIDER_PREFIXES: Dict[str, str] = {"groq": GROQ_PREFIX, "gemini": GEMINI_PREFIX}


def provider_prefix(provider: Any) -> str:
    return PROVIDER_PREFIXES.get(str(provider or "local").strip().lower(), "")


def provider_model_ids(provider: Any, models: List[str]) -> List[str]:
    """Models of the chosen provider; for local, every name without a prefix."""
    prefix = provider_prefix(provider)
    if not prefix:
        return [m for m in models if not is_groq_model(m) and not is_gemini_model(m)]
    return [m for m in models if str(m).startswith(prefix)]


def pick_provider_model(provider: Any, model: Any, models: List[str], fallback: str = "") -> str:
    """Keep the picked model only if it belongs to the provider in Ajustes."""
    prefix = provider_prefix(provider)
    text = str(model or "").strip()
    if prefix:
        own = provider_model_ids(provider, models)
        # Solo se respeta lo elegido si es un modelo que existe en ese proveedor.
        if text.startswith(prefix) and (not own or text in own):
            return text
        if own:
            return own[0]
        key = str(provider or "").strip().lower()
        known = GEMINI_FALLBACK_MODELS if key == "gemini" else GROQ_FALLBACK_MODELS
        return prefix + known[0]
    if text and not is_groq_model(text) and not is_gemini_model(text):
        return text
    return fallback


def _no_window_flags() -> int:
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


LOOPBACK_RE = re.compile(r"^https?://(127\.0\.0\.1|localhost|\[::1\])([:/]|$)")


def _registry_ollama() -> Optional[str]:
    """Read the install folder from Add/Remove Programs, for non-standard paths."""
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:
        return None
    hives = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
        ),
    )
    for hive, subkey in hives:
        try:
            root = winreg.OpenKey(hive, subkey)
        except OSError:
            continue
        with root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                try:
                    entry = winreg.OpenKey(root, winreg.EnumKey(root, index))
                except OSError:
                    continue
                with entry:
                    try:
                        display = str(winreg.QueryValueEx(entry, "DisplayName")[0])
                        location = str(winreg.QueryValueEx(entry, "InstallLocation")[0])
                    except OSError:
                        continue
                if "ollama" not in display.lower() or not location.strip():
                    continue
                candidate = Path(location.strip().strip('"')) / "ollama.exe"
                if candidate.exists():
                    return str(candidate)
    return None


def find_ollama() -> Optional[str]:
    """Locate the CLI even when PATH was set before Ollama was installed."""
    found = shutil.which("ollama")
    if found:
        return found
    roots = (
        os.getenv("LOCALAPPDATA"),
        os.getenv("APPDATA"),
        os.getenv("ProgramFiles"),
        os.getenv("ProgramFiles(x86)"),
        os.getenv("ProgramW6432"),
    )
    relatives = (
        ("Programs", "Ollama"),
        ("Ollama",),
        ("Programs", "Ollama", "bin"),
    )
    for root in filter(None, roots):
        for relative in relatives:
            candidate = Path(root).joinpath(*relative, "ollama.exe")
            if candidate.exists():
                return str(candidate)
    return _registry_ollama()


def _ollama_version(binary: str) -> Optional[str]:
    try:
        result = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=_no_window_flags(),
        )
        output = (result.stdout or result.stderr or "").strip()
        return output.splitlines()[0].strip() if output else None
    except Exception:
        return None


def post_json(url: str, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    """POST a JSON payload to Ollama and decode the answer."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = str(json.loads(exc.read().decode("utf-8")).get("error") or "")
        except Exception:
            detail = ""
        raise RuntimeError(
            f"Ollama respondió {exc.code}: {detail or exc.reason}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"No se pudo conectar con Ollama en {url}: {exc.reason}"
        ) from exc


def get_json(url: str, timeout: float) -> Dict[str, Any]:
    """GET a JSON document from Ollama."""
    request = urllib.request.Request(
        url, headers={"Accept": "application/json"}, method="GET"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Ollama respondió {exc.code}: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Sin conexión con Ollama: {exc.reason}") from exc


THINK_BLOCK_RE = re.compile(r"<(think|thinking|reasoning)>.*?</\1>", re.S | re.I)
REASONING_RE = re.compile(r"deepseek[-_]?r1|qwq|reasoner|marco-o1|thinking", re.I)


def _strip_fences(text: str) -> str:
    """Quita los bloques de markdown que envuelven al JSON."""
    text = re.sub(r"```[a-zA-Z0-9_-]*\n?", "", str(text or ""))
    return text.replace("```", "").strip()


def _object_slice(text: str) -> str:
    """Primer objeto {...} completo, sin contar llaves dentro de textos."""
    start = text.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return text[start : index + 1]
        start = text.find("{", start + 1)
    return ""


def _repair_json(text: str) -> str:
    """Arregla los errores típicos de los modelos chicos."""
    text = (
        text.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    # Saltos y tabuladores dentro de un texto rompen el JSON: pasan a espacio.
    return re.sub(r"[\x00-\x1f\x7f]+", " ", text)


def json_object(raw: str) -> Dict[str, Any]:
    """Parse a model answer, tolerating fences, reasoning, prose and small slips.

    Un modelo puede devolver el JSON perfecto, o el JSON dentro de un bloque de
    markdown, o su razonamiento antes del JSON, o una coma de más. Todos esos
    casos se leen acá: un reintento por un carácter mal puesto es tiempo perdido.
    """
    text = _strip_fences(THINK_BLOCK_RE.sub("", str(raw or "")))
    if not text:
        raise RuntimeError("El modelo no devolvió un objeto JSON.")
    candidates = [text]
    sliced = _object_slice(text)
    if sliced:
        candidates.append(sliced)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            candidates.append(text[start : end + 1])
    for candidate in candidates:
        for value in (candidate, _repair_json(candidate)):
            try:
                data = json.loads(value)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                return data
            if isinstance(data, list):
                # Algunos modelos devuelven la lista y no el objeto que la envuelve.
                merged: Dict[str, Any] = {}
                for item in data:
                    if isinstance(item, dict):
                        for key, entry in item.items():
                            merged.setdefault(str(key), entry)
                if merged:
                    return merged
    # Último recurso: un literal de Python con comillas simples o True/False.
    for candidate in candidates:
        literal = _repair_json(candidate)
        literal = (
            literal.replace("true", "True").replace("false", "False").replace("null", "None")
        )
        try:
            data = ast.literal_eval(literal)
        except Exception:
            continue
        if isinstance(data, dict):
            return data
    raise RuntimeError("El modelo no devolvió un objeto JSON.")


JSON_RETRY_NOTE = (
    "La respuesta anterior no se pudo leer como JSON: venía cortada o mal formada. "
    "Devolvé únicamente el objeto JSON completo, cerrando todas las llaves y comillas, "
    "sin markdown y sin texto antes ni después. Si el texto es muy largo, acortalo "
    "para que el JSON entre completo."
)


def chat_json(
    base_url: str,
    model: str,
    system: str,
    user: str,
    *,
    timeout: float = 600.0,
    max_tokens: int = 900,
    temperature: float = 0.7,
    attempts: int = 3,
) -> Dict[str, Any]:
    """Ask Ollama for a JSON answer.

    A truncated or malformed answer (the model ran out of tokens, or closed a
    string wrong) is not fatal: the previous reply is sent back with a short
    note and the model gets another chance, with a slightly larger token budget.
    `think` is dropped for models that reject it.
    """
    if is_groq_model(model):
        return _groq_chat_json(
            model,
            system,
            user,
            timeout=timeout,
            max_tokens=max_tokens,
            temperature=temperature,
            attempts=attempts,
        )
    if is_gemini_model(model):
        return _gemini_chat_json(
            model,
            system,
            user,
            timeout=timeout,
            max_tokens=max_tokens,
            temperature=temperature,
            attempts=attempts,
        )

    url = str(base_url).rstrip("/") + "/api/chat"
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    predict = max(64, int(max_tokens))
    if REASONING_RE.search(str(model or "")):
        # Un modelo que razona gasta tokens pensando antes de escribir el JSON;
        # si el presupuesto se acaba, devuelve el razonamiento y el texto vacío.
        predict = min(8000, max(predict * 3, 1600))
    last_error: Optional[Exception] = None
    for attempt in range(max(1, attempts)):
        payload: Dict[str, Any] = {
            "model": model,
            "stream": False,
            "format": "json",
            # Los modelos con razonamiento gastarían los tokens en `thinking`.
            "think": False,
            "messages": messages,
            "options": {
                "temperature": temperature,
                "num_predict": predict,
                "repeat_penalty": round(1.12 + attempt * 0.06, 2),
                "repeat_last_n": 128,
            },
        }
        try:
            raw = post_json(url, payload, timeout)
        except RuntimeError as exc:
            if "think" in str(exc).lower() and "think" in payload:
                payload.pop("think", None)
                raw = post_json(url, payload, timeout)
            else:
                last_error = exc
                if attempt + 1 >= attempts:
                    raise
                time.sleep(1.0)
                continue
        message = raw.get("message") or {}
        content = str(
            (message.get("content") if isinstance(message, dict) else "") or ""
        )
        thinking = str(
            (message.get("thinking") if isinstance(message, dict) else "") or ""
        )
        try:
            # Los modelos que razonan (DeepSeek-R1) dejan el JSON en `content` y
            # el razonamiento en `thinking`; si el texto vino vacío, se busca ahí.
            return json_object(content.strip() or thinking)
        except RuntimeError as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                break
            messages = messages + [
                {"role": "assistant", "content": str(content or "")[:4000]},
                {"role": "user", "content": JSON_RETRY_NOTE},
            ]
            # El JSON suele cortarse por longitud: damos más margen al reintento.
            predict = min(8000, max(predict + 400, int(predict * 1.5)))
            time.sleep(0.5)
    raise RuntimeError(f"{last_error} (reintentos agotados)")


def _same_model(left: str, right: str) -> bool:
    if left == right:
        return True
    if ":" not in left and right.split(":", 1)[0] == left:
        return True
    if ":" not in right and left.split(":", 1)[0] == right:
        return True
    return False


class AIService:
    def __init__(self, transport) -> None:
        self.transport = transport
        self.settings: Dict[str, Any] = normalize_ai({})
        self.queue: Optional[asyncio.Queue] = None
        self.task: Optional[asyncio.Task] = None
        self.recent: deque = deque(maxlen=6)
        self.last_text = ""
        self.last_error: Optional[str] = None
        self.last_at = 0.0
        self.tts = None
        self._pull_lock = threading.Lock()
        self._pull: Dict[str, Any] = self._empty_pull()
        self._pull_thread: Optional[threading.Thread] = None

    @staticmethod
    def _empty_pull() -> Dict[str, Any]:
        return {
            "running": False,
            "model": "",
            "status": "idle",
            "completed": 0,
            "total": 0,
            "percent": 0,
            "error": None,
            "started": 0.0,
            "updated": 0.0,
        }

    def attach_tts(self, service: Any) -> None:
        """Optional voice service: turns every reply into a short WAV."""
        self.tts = service

    def update_settings(self, raw: Any) -> None:
        self.settings = normalize_ai(raw)
        # The provider in Ajustes decides the prefix of the configured model.
        self.settings["model"] = resolve_model(
            self.settings.get("provider"), self.settings.get("model")
        )
        set_groq_keys(self.settings.get("groq_keys"))
        set_gemini_keys(self.settings.get("gemini_keys"))

    async def start(self) -> None:
        if self.task is not None and not self.task.done():
            return
        if self.queue is None:
            self.queue = asyncio.Queue(maxsize=12)
        self.task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        if self.task is None:
            return
        self.task.cancel()
        try:
            await self.task
        except asyncio.CancelledError:
            pass
        self.task = None

    async def handle(self, event: Any) -> None:
        if not self.settings.get("enabled") or self.queue is None:
            return
        kind = str(getattr(event, "kind", ""))
        if kind not in self.settings.get("respond_to", []):
            return

        user = getattr(event, "user", None)
        nickname = str(getattr(user, "nickname", "") or getattr(user, "id", "") or "alguien")
        user_id = str(getattr(user, "id", "") or nickname)
        avatar = getattr(user, "avatar", None)
        data = getattr(event, "data", {}) or {}
        text = str(data.get("text") or "").strip()
        gift = str(data.get("gift") or "").strip()
        count = int(data.get("count") or 1)

        if kind == "comment" and not text:
            return
        if kind == "gift" and not gift:
            return

        if kind == "comment":
            self.recent.append(f"@{nickname}: {text[:180]}")
        elif kind == "join":
            self.recent.append(f"@{nickname} entró al LIVE")
        elif kind == "gift":
            self.recent.append(f"@{nickname} envió {gift} x{count}")

        item = {
            "kind": kind,
            "user": {"id": user_id, "nickname": nickname, "avatar": avatar},
            "text": text,
            "gift": gift,
            "count": count,
            "ts": float(getattr(event, "ts", time.time()) or time.time()),
        }
        try:
            if self.queue.full():
                try:
                    self.queue.get_nowait()
                    self.queue.task_done()
                except asyncio.QueueEmpty:
                    pass
            self.queue.put_nowait(item)
        except asyncio.QueueFull:
            pass

    async def _worker(self) -> None:
        assert self.queue is not None
        while True:
            item = await self.queue.get()
            try:
                if not self.settings.get("enabled"):
                    continue
                if time.time() - item["ts"] > 25:
                    continue
                cooldown = float(self.settings.get("cooldown") or 0)
                if cooldown > 0:
                    wait = cooldown - (time.time() - self.last_at)
                    if wait > 0:
                        await asyncio.sleep(wait)
                text = await self._generate(item)
                if not text:
                    continue
                self.last_text = text
                self.last_at = time.time()
                self.last_error = None
                audio = None
                if self.tts is not None:
                    try:
                        audio = await self.tts.speak(text)
                    except Exception as exc:  # never lose the text over a voice bug
                        print(f"[ai] tts error: {exc}")
                await self.transport.broadcast(
                    {
                        "type": "ai",
                        "ai": {
                            "kind": "ai",
                            "text": text,
                            "user": item["user"],
                            "event": item["kind"],
                            "model": self.settings.get("model"),
                            "audio": audio,
                            "ts": time.time(),
                        },
                    }
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = str(exc)
                self.last_at = time.time()
                print(f"[ai] generation error: {exc}")
            finally:
                self.queue.task_done()

    def _event_line(self, item: Dict[str, Any]) -> str:
        nickname = item["user"].get("nickname") or "alguien"
        if item["kind"] == "comment":
            return f'Comentario de @{nickname}: "{item["text"][:400]}"'
        if item["kind"] == "join":
            return f"@{nickname} acaba de entrar al LIVE."
        if item["kind"] == "gift":
            return f"@{nickname} envió el regalo {item['gift']} x{item['count']}."
        return f"Evento {item['kind']} de @{nickname}."

    async def _generate(self, item: Dict[str, Any]) -> str:
        context = "\n".join(list(self.recent)[-5:])
        event_line = self._event_line(item)
        user_prompt = (
            f"Contexto reciente del chat:\n{context or '(sin contexto)'}\n\n"
            f"Evento actual: {event_line}\n\n"
            "Respondé ahora como el co-host del stream. Sé breve, natural y no repitas "
            "el comentario textualmente."
        )
        messages = [
            {"role": "system", "content": self.settings["system_prompt"]},
            {"role": "user", "content": user_prompt},
        ]
        result = await asyncio.to_thread(self._chat, messages, self.settings)
        text = self._extract_text(result)
        if not text:
            raise RuntimeError(self._empty_reason(result))
        return text

    @staticmethod
    def _empty_reason(result: Dict[str, Any]) -> str:
        message = result.get("message") or {}
        thinking = message.get("thinking") if isinstance(message, dict) else ""
        if str(thinking or "").strip():
            return (
                "El modelo gastó los tokens razonando y no dejó texto para el LIVE. "
                "Subí el máximo de tokens o usá un modelo sin razonamiento."
            )
        return "El modelo respondió vacío. Probá otro modelo o revisá el prompt."

    @staticmethod
    def _extract_text(result: Dict[str, Any]) -> str:
        message = result.get("message") or {}
        text = message.get("content") if isinstance(message, dict) else ""
        if not text:
            text = result.get("response") or ""
        return str(text).strip()

    def _chat(self, messages, cfg: Dict[str, Any]) -> Dict[str, Any]:
        if is_groq_model(cfg.get("model")):
            text = _groq_complete(
                cfg["model"],
                messages,
                timeout=float(cfg["timeout"]),
                max_tokens=int(cfg["max_tokens"]),
                temperature=float(cfg["temperature"]),
            )
            return {"message": {"content": text}}
        if is_gemini_model(cfg.get("model")):
            text = _gemini_complete(
                cfg["model"],
                messages,
                timeout=float(cfg["timeout"]),
                max_tokens=int(cfg["max_tokens"]),
                temperature=float(cfg["temperature"]),
            )
            return {"message": {"content": text}}
        url = str(cfg["base_url"]).rstrip("/") + "/api/chat"
        payload = {
            "model": cfg["model"],
            "messages": messages,
            "stream": False,
            # Los modelos con razonamiento gastan los tokens en `thinking` y
            # devuelven el texto vacío, así que se les pide la respuesta directa.
            "think": False,
            "options": {
                "temperature": cfg["temperature"],
                "num_predict": cfg["max_tokens"],
            },
        }
        try:
            return post_json(url, payload, float(cfg["timeout"]))
        except RuntimeError as exc:
            if "think" not in str(exc).lower():
                raise
            # Modelos que no aceptan el parámetro: se repite sin él.
            payload.pop("think", None)
            return post_json(url, payload, float(cfg["timeout"]))

    async def test(self, raw_ai: Any = None, prompt: Optional[str] = None) -> str:
        cfg = normalize_ai(raw_ai if isinstance(raw_ai, dict) else self.settings)
        cfg["model"] = resolve_model(cfg.get("provider"), cfg.get("model"))
        sample = prompt or (
            'Comentario de @test: "¡Hola! ¿Qué se cocina hoy?"\n'
            "Respondé como el co-host, en una o dos frases."
        )
        messages = [
            {"role": "system", "content": cfg["system_prompt"]},
            {"role": "user", "content": sample},
        ]
        result = await asyncio.to_thread(self._chat, messages, cfg)
        text = self._extract_text(result)
        if not text:
            raise RuntimeError(self._empty_reason(result))
        return text

    async def ollama_status(self, base_url: Optional[str] = None) -> Dict[str, Any]:
        cfg = normalize_ai(
            {**self.settings, "base_url": base_url or self.settings.get("base_url")}
        )
        base = str(cfg["base_url"]).rstrip("/")
        remote = not LOOPBACK_RE.match(base)
        binary = find_ollama()
        version = await asyncio.to_thread(_ollama_version, binary) if binary else None
        models = []
        running = False
        error = None
        try:
            tags = await asyncio.to_thread(get_json, base + "/api/tags", 3.0)
            running = True
            for item in tags.get("models") or []:
                name = str(item.get("name") or item.get("model") or "").strip()
                if name and name not in models:
                    models.append(name)
            models.sort()
        except Exception as exc:
            error = str(exc)

        installed = bool(binary) or running
        model = str(cfg["model"])
        model_present = any(_same_model(name, model) for name in models)
        detail = f" ({error})" if error and not running else ""
        if not running:
            if installed:
                error = (
                    f"Ollama está instalado pero no responde en {base}{detail}. "
                    "Abrí Ollama (o ejecutá `ollama serve`) y reintentá."
                )
            elif remote:
                error = (
                    f"No se pudo conectar con {base}{detail}. Si Ollama corre en otra "
                    "máquina, arrancalo con OLLAMA_HOST=0.0.0.0 y permití el puerto 11434."
                )
            else:
                error = (
                    "No encontramos Ollama en este equipo"
                    f"{detail}. Descargalo para usar la IA local."
                )
        elif not model_present:
            error = f"El modelo {model} no está descargado. Podés descargarlo desde acá."

        return {
            "installed": installed,
            "remote": remote,
            "running": running,
            "binary": binary,
            "version": version,
            "base_url": base,
            "models": models,
            "model": model,
            "model_present": model_present,
            "error": error,
            "install_url": OLLAMA_INSTALL_URL,
            "pull": self.pull_status(),
            "groq": groq_status(),
            "gemini": gemini_status(),
        }

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": bool(self.settings.get("enabled")),
            "model": self.settings.get("model"),
            "respond_to": list(self.settings.get("respond_to") or []),
            "last_text": self.last_text,
            "last_error": self.last_error,
            "last_at": self.last_at,
            "queue": self.queue.qsize() if self.queue is not None else 0,
            "pull": self.pull_status(),
            "groq": groq_status(),
            "gemini": gemini_status(),
            "provider": self.settings.get("provider") or "local",
        }

    def open_install_page(self) -> None:
        webbrowser.open(OLLAMA_INSTALL_URL)

    def pull_status(self) -> Dict[str, Any]:
        with self._pull_lock:
            return dict(self._pull)

    def start_pull(self, model: str) -> Dict[str, Any]:
        clean = str(model or "").strip()
        if not clean:
            raise ValueError("Falta el nombre del modelo")
        with self._pull_lock:
            if self._pull.get("running"):
                return dict(self._pull)
            self._pull = {
                "running": True,
                "model": clean,
                "status": "starting",
                "completed": 0,
                "total": 0,
                "percent": 0,
                "error": None,
                "started": time.time(),
                "updated": time.time(),
            }
            base = str(self.settings["base_url"]).rstrip("/")
            self._pull_thread = threading.Thread(
                target=self._pull_worker, args=(clean, base), daemon=True
            )
            self._pull_thread.start()
            return dict(self._pull)

    def _update_pull(self, **changes: Any) -> None:
        with self._pull_lock:
            self._pull.update(changes)
            self._pull["updated"] = time.time()

    def _pull_worker(self, model: str, base: str) -> None:
        try:
            request = urllib.request.Request(
                base + "/api/pull",
                data=json.dumps({"model": model, "stream": True}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=600) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8").strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    total = int(data.get("total") or 0)
                    completed = int(data.get("completed") or 0)
                    percent = int(completed * 100 / total) if total else 0
                    status = str(data.get("status") or "descargando")
                    self._update_pull(
                        status=status,
                        completed=completed,
                        total=total,
                        percent=max(0, min(100, percent)),
                    )
                    if status == "success":
                        self._update_pull(running=False, percent=100, status="listo")
                        return
            self._update_pull(running=False, status="listo", percent=100)
        except Exception as exc:
            self._update_pull(running=False, status="error", error=str(exc))
