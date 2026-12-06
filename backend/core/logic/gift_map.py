"""Gift -> action mapping loaded from JSON."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

DEFAULT_MAP: Dict[str, str] = {
    "Rose": "burst",
    "TikTok": "shockwave",
    "Galaxy": "shockwave",
    "Heart": "heal",
    "Donut": "spin",
    "GG": "cheer",
}


def load(path: Path) -> Dict[str, str]:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except Exception as exc:
            print(f"[gift_map] failed to load {path}: {exc}")
    return dict(DEFAULT_MAP)


def save(path: Path, mapping: Dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mapping, indent=2, ensure_ascii=False), encoding="utf-8")
