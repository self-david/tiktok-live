"""Copy the integrated town_engine into the Tauri resources so the installer ships it.

Usage:
    python scripts/prepare_town_engine.py [source_dir]

Source defaults to $TOWN_ENGINE_SRC or <repo>/town_engine.
Destination: desktop/src-tauri/resources/town-engine (git-ignored, bundled by
Tauri as the "town-engine" resource). Caches, virtualenvs and clips are left
behind on purpose.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

EXCLUDE_DIRS = {
    ".git", ".venv", ".claude", "__pycache__", ".mypy_cache", "my-notes",
}
EXCLUDE_FILES = {"keys.env", "keys.example.env", "settings.json", "demo_preview.mp4"}


def _skip(src: Path, rel: Path) -> bool:
    parts = set(rel.parts)
    if parts & EXCLUDE_DIRS:
        return True
    if src.name in EXCLUDE_FILES:
        return True
    # Old renders and build caches are outputs, not engine.
    if rel.parts[:2] in (("bounce", "clips"), ("assets", "cache")):
        return True
    if src.suffix == ".pyc":
        return True
    return False


def _app_version(root: Path, dst: Path) -> str:
    conf = root / "desktop" / "src-tauri" / "tauri.conf.json"
    try:
        ver = str(json.loads(conf.read_text(encoding="utf-8")).get("version") or "0.0.0")
    except Exception:
        ver = "0.0.0"
    import hashlib
    h = hashlib.sha1()
    for p in sorted(dst.rglob("*.py")):
        try:
            h.update(str(p.relative_to(dst)).encode("utf-8"))
            h.update(p.read_bytes())
        except OSError:
            pass
    return f"{ver}-{h.hexdigest()[:10]}"


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        os.getenv("TOWN_ENGINE_SRC") or (root / "town_engine")
    )
    if not (src / "make_video.py").exists():
        print(f"ERROR: town_engine not found at {src}", file=sys.stderr)
        return 1
    dst = root / "desktop" / "src-tauri" / "resources" / "town-engine"
    if dst.exists():
        shutil.rmtree(dst)

    def ignore(dirpath: str, names: list[str]) -> list[str]:
        base = Path(dirpath)
        out = []
        for name in names:
            rel = (base / name).relative_to(src)
            if _skip(base / name, rel):
                out.append(name)
        return out

    shutil.copytree(src, dst, ignore=ignore)
    (dst / "bounce" / "clips").mkdir(parents=True, exist_ok=True)
    (dst / ".engine-version").write_text(_app_version(root, dst), encoding="utf-8")
    total = sum(p.stat().st_size for p in dst.rglob("*") if p.is_file())
    print(f"town-engine copied: {total / 1048576:.1f} MB -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
