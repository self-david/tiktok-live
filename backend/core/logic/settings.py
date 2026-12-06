"""User settings persisted as JSON (connection, overlay, sounds, audio)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict

SOUND_NAMES = ["none", "chime", "pop", "coin", "cheer", "whoosh", "alert"]
ANIMATION_STYLES = ["confetti", "burst", "hearts", "none"]
SOUND_EVENTS = ["join", "comment", "gift", "like", "follow", "action"]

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
    return data


def load(path: Path) -> Dict[str, Any]:
    if path.exists():
        try:
            return normalize(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:  # never block startup on a corrupt file
            print(f"[settings] failed to load {path}: {exc}")
    return normalize({})


def save(path: Path, settings: Any) -> Dict[str, Any]:
    data = normalize(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data
