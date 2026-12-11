"""User settings persisted as JSON (connection, overlay, sounds, audio)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict

SOUND_NAMES = ["none", "chime", "pop", "coin", "cheer", "whoosh", "alert"]
ANIMATION_STYLES = ["confetti", "burst", "hearts", "none"]
SOUND_EVENTS = ["join", "comment", "gift", "like", "follow", "action"]
AI_RESPOND_TO = ["comment", "join", "gift"]
TTS_ENGINES = ["kokoro", "supertonic"]
TTS_VOICES = {
    "kokoro": ["ef_dora", "em_alex", "em_santa"],
    "supertonic": ["F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5"],
}

DEFAULT_AI: Dict[str, Any] = {
    "enabled": False,
    "base_url": "http://127.0.0.1:11434",
    "model": "nemotron-3.5-bolt:e4b",
    # Which provider answers: "local" (Ollama), "groq" or "gemini".
    "provider": "local",
    # Groq keys live in the engine only: the UI gets names and a masked hint.
    "groq_keys": [],
    # Gemini keys follow the same rule: stored here, masked in the UI.
    "gemini_keys": [],
    "system_prompt": (
        "Sos el co-host conversacional de un LIVE de TikTok. Respondé en español "
        "rioplatense, en 1 o 2 frases cortas, con humor y sin markdown. Leé el "
        "comentario o evento y contestá como si estuvieras en el stream. No inventes "
        "datos personales ni prometas cosas que no podés cumplir."
    ),
    "temperature": 0.7,
    "max_tokens": 120,
    "cooldown": 5.0,
    "timeout": 60.0,
    "respond_to": ["comment", "join", "gift"],
}

DEFAULT_TTS: Dict[str, Any] = {
    "enabled": False,
    "engine": "kokoro",
    "voice": "ef_dora",
    "speed": 1.0,
    "volume": 0.9,
    "lang": "es",
}

DEFAULT_SETTINGS: Dict[str, Any] = {
    "tiktok": {"user": "", "sign_api_key": ""},
    "overlay": {"game": "robotArena"},
    "audio": {"master": 0.8, "muted": False},
    "sounds": {
        "join": {"sound": "pop", "volume": 0.6},
        "comment": {"sound": "none", "volume": 0.6},
        "gift": {"sound": "none", "volume": 0.8},
        "like": {"sound": "none", "volume": 0.5},
        "follow": {"sound": "chime", "volume": 0.7},
        "action": {"sound": "coin", "volume": 0.9},
    },
    "animations": {
        "enabled": True,
        "style": "confetti",
        "duration": 1.8,
        "intensity": 0.8,
    },
    "ai": copy.deepcopy(DEFAULT_AI),
    "tts": copy.deepcopy(DEFAULT_TTS),
}


def _merge(base: Dict[str, Any], patch: Any) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    if not isinstance(patch, dict):
        return out
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _clamp(value: Any, low: float, high: float, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    return max(low, min(high, number))


MAX_GROQ_KEYS = 16
MAX_GEMINI_KEYS = 16
AI_PROVIDERS = ["local", "groq", "gemini"]


def clean_groq_key(value: Any) -> str:
    """Keys are pasted with stray spaces or line breaks: remove all whitespace."""
    return "".join(str(value or "").split())[:200]


def normalize_groq_keys(raw: Any, label: str = "Groq") -> list:
    """Keep only usable {name, key} pairs, with a unique name per entry."""
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    seen = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()[:60] or f"{label} {index + 1}"
        key = clean_groq_key(item.get("key"))
        if not key or name.lower() in seen:
            continue
        seen.add(name.lower())
        out.append({"name": name, "key": key})
        if len(out) >= MAX_GROQ_KEYS:
            break
    return out


def normalize_gemini_keys(raw: Any) -> list:
    return normalize_groq_keys(raw, "Gemini")


def merge_groq_keys(incoming: Any, existing: Any, label: str = "Groq") -> list:
    """Apply the UI list over the stored keys.

    Entries without a key are masked copies: keep the stored secret. Entries
    missing from the incoming list are also kept, because the UI may be showing
    settings loaded before a new key was added.
    """
    old = normalize_groq_keys(existing, label)
    if not isinstance(incoming, (list, tuple)):
        return old
    order = [item["name"].lower() for item in old]
    by_name = {item["name"].lower(): dict(item) for item in old}
    for index, item in enumerate(incoming):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()[:60] or f"{label} {index + 1}"
        low = name.lower()
        if item.get("remove") or item.get("delete"):
            by_name.pop(low, None)
            if low in order:
                order.remove(low)
            continue
        key = clean_groq_key(item.get("key"))
        if not key:
            continue
        if low not in by_name:
            order.append(low)
        by_name[low] = {"name": name, "key": key}
    return [by_name[low] for low in order if low in by_name][:MAX_GROQ_KEYS]


def merge_gemini_keys(incoming: Any, existing: Any) -> list:
    return merge_groq_keys(incoming, existing, "Gemini")


def mask_key(key: Any) -> str:
    """Short hint for the UI: never the full key."""
    text = str(key or "").strip()
    if not text:
        return ""
    return "…" + text[-4:] if len(text) > 8 else "…"


def normalize_ai(raw: Any) -> Dict[str, Any]:
    """Validate the Ollama/AI section without ever letting bad input through."""
    data = _merge(DEFAULT_AI, raw if isinstance(raw, dict) else {})
    base_url = str(data.get("base_url") or "").strip().rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        base_url = DEFAULT_AI["base_url"]
    model = str(data.get("model") or "").strip()[:200] or DEFAULT_AI["model"]
    prompt = str(data.get("system_prompt") or "").strip()[:4000] or DEFAULT_AI["system_prompt"]

    provider = str(data.get("provider") or "local").strip().lower()
    if provider not in AI_PROVIDERS:
        provider = "local"

    respond = data.get("respond_to")
    if not isinstance(respond, list):
        respond = DEFAULT_AI["respond_to"]
    clean_respond = []
    for kind in respond:
        value = str(kind)
        if value in AI_RESPOND_TO and value not in clean_respond:
            clean_respond.append(value)

    return {
        "enabled": bool(data.get("enabled", False)),
        "base_url": base_url[:300],
        "model": model,
        "provider": provider,
        "groq_keys": normalize_groq_keys(data.get("groq_keys")),
        "gemini_keys": normalize_gemini_keys(data.get("gemini_keys")),
        "system_prompt": prompt,
        "temperature": _clamp(data.get("temperature"), 0.0, 2.0, 0.7),
        "max_tokens": int(_clamp(data.get("max_tokens"), 16, 1024, 120)),
        "cooldown": _clamp(data.get("cooldown"), 0.0, 60.0, 5.0),
        "timeout": _clamp(data.get("timeout"), 5.0, 300.0, 60.0),
        "respond_to": clean_respond,
    }


def normalize_tts(raw: Any) -> Dict[str, Any]:
    """Validate the voice section and keep the voice valid for its engine."""
    data = _merge(DEFAULT_TTS, raw if isinstance(raw, dict) else {})
    engine = str(data.get("engine") or "").strip().lower()
    if engine not in TTS_ENGINES:
        engine = DEFAULT_TTS["engine"]
    voices = TTS_VOICES[engine]
    voice = str(data.get("voice") or "").strip()
    if voice not in voices:
        voice = voices[0]
    lang = str(data.get("lang") or "es").strip().lower()[:8] or "es"
    return {
        "enabled": bool(data.get("enabled", False)),
        "engine": engine,
        "voice": voice,
        "speed": _clamp(data.get("speed"), 0.5, 2.0, 1.0),
        "volume": _clamp(data.get("volume"), 0.0, 1.0, 0.9),
        "lang": lang,
    }


def normalize(raw: Any) -> Dict[str, Any]:
    """Merge with defaults and coerce every field to a safe value."""
    data = _merge(DEFAULT_SETTINGS, raw if isinstance(raw, dict) else {})

    tiktok = data.get("tiktok") or {}
    data["tiktok"] = {
        "user": str(tiktok.get("user") or "").strip().lstrip("@"),
        "sign_api_key": str(tiktok.get("sign_api_key") or "").strip(),
    }

    overlay = data.get("overlay") or {}
    data["overlay"] = {"game": str(overlay.get("game") or "robotArena")}

    audio = data.get("audio") or {}
    data["audio"] = {
        "master": _clamp(audio.get("master"), 0.0, 1.0, 0.8),
        "muted": bool(audio.get("muted")),
    }

    sounds = data.get("sounds") or {}
    clean_sounds = {}
    for event in SOUND_EVENTS:
        item = sounds.get(event) or {}
        name = str(item.get("sound") or "none")
        clean_sounds[event] = {
            "sound": name if name in SOUND_NAMES else "none",
            "volume": _clamp(item.get("volume"), 0.0, 1.0, 0.7),
        }
    data["sounds"] = clean_sounds

    animations = data.get("animations") or {}
    style = str(animations.get("style") or "confetti")
    data["animations"] = {
        "enabled": bool(animations.get("enabled", True)),
        "style": style if style in ANIMATION_STYLES else "confetti",
        "duration": _clamp(animations.get("duration"), 0.4, 8.0, 1.8),
        "intensity": _clamp(animations.get("intensity"), 0.0, 1.0, 0.8),
    }
    data["ai"] = normalize_ai(data.get("ai"))
    data["tts"] = normalize_tts(data.get("tts"))
    return data


def load(path: Path) -> Dict[str, Any]:
    if path.exists():
        try:
            return normalize(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:  # never block startup on a corrupt file
            print(f"[settings] failed to load {path}: {exc}")
    return normalize({})


def public_settings(data: Dict[str, Any]) -> Dict[str, Any]:
    """Settings that are safe to send to the UI: never the stored signing key."""
    out = copy.deepcopy(data)
    tiktok = out.get("tiktok") if isinstance(out.get("tiktok"), dict) else {}
    out["tiktok"] = {
        "user": str(tiktok.get("user") or ""),
        "sign_api_key": "",
        "has_sign_api_key": bool(str(tiktok.get("sign_api_key") or "").strip()),
    }
    ai = out.get("ai") if isinstance(out.get("ai"), dict) else {}
    for field in ("groq_keys", "gemini_keys"):
        keys = ai.get(field) if isinstance(ai.get(field), list) else []
        ai[field] = [
            {
                "name": str(item.get("name") or ""),
                "has_key": True,
                "masked": mask_key(item.get("key")),
            }
            for item in keys
            if isinstance(item, dict)
        ]
        ai["has_" + field] = bool(ai[field])
    out["ai"] = ai
    return out


def save(path: Path, settings: Any) -> Dict[str, Any]:
    data = normalize(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data
