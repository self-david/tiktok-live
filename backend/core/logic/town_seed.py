"""Seed and enrich the asset catalogue from the integrated town_engine.

On first run (or when upgrading from v1 -> v2), index the engine's real
characters, sets (setinfo + render/setlib), procedural props & creatures
(propinfo), 3D models and SFX library into `assets.json` with `meta`
identifiers so the Roblox tab can use every asset directly.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MIME_BY_EXT = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg",
    ".glb": "model/gltf-binary", ".gltf": "model/gltf-binary", ".bin": "application/octet-stream",
}

SET_LABELS = {
    "school_front": "Calle frente a la escuela",
    "school_hall": "Pasillo de la escuela",
    "school_hall_night": "Pasillo de noche",
    "cafeteria": "Comedor de la escuela",
    "driveway": "Casa y entrada",
    "bedroom": "Cuarto con espejo",
    "park": "Parque",
    "playground": "Patio de juegos",
    "dining_room": "Comedor de casa",
    "doctor_office": "Consultorio médico",
    "map_room": "Sala de mapas",
    "north_pole": "Polo Norte",
    "maze_gate": "Plaza del laberinto",
    "maze_hall": "Pasillo del laberinto",
    "maze_deadend": "Callejón del laberinto",
    "maze_exit": "Salida del laberinto",
    "maze_aerial": "Vista aérea del laberinto",
    "baseplate": "Mundo base",
    "baseplate_night": "Mundo base de noche",
}

CREATURES: List[Dict[str, str]] = [
    {"id": "turkey", "name": "Pavo", "notes": "Transformación o criatura caminante (verbo turkey)."},
    {"id": "pigeon", "name": "Paloma", "notes": "Paloma estilo Roblox (turkey con style='pigeon')."},
    {"id": "beetle", "name": "Escarabajo", "notes": "Insecto con gorra opcional (beetle)."},
    {"id": "ladybug", "name": "Mariquita", "notes": "Mariquita (ladybug / ladybug:sash para alcalde)."},
    {"id": "firefly", "name": "Luciérnaga", "notes": "Insecto volador con cola luminosa (firefly)."},
    {"id": "cootie", "name": "Bicho / piojo", "notes": "Bicho pequeño para enjambres (cootie)."},
    {"id": "queen", "name": "Reina bicho", "notes": "Criatura gigante antagonista (queen)."},
    {"id": "gatekeeper", "name": "Guardián gigante", "notes": "Gigante del laberinto (gatekeeper, escala ~3.2)."},
]


def bundled_engine_dir() -> Optional[Path]:
    """Integrated Town engine inside the repo or installed app bundle."""
    candidates: List[Optional[Path]] = []
    if os.getenv("TOWN_ENGINE_DIR"):
        candidates.append(Path(os.environ["TOWN_ENGINE_DIR"]))
    appdata = (
        Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "town-engine"
        if (os.getenv("APPDATA") or Path.home())
        else None
    )
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates += [
            appdata,
            exe_dir.parent / "town-engine",
            exe_dir / "town-engine",
            exe_dir / "resources" / "town-engine",
            exe_dir.parent / "resources" / "town-engine",
        ]
    else:
        here = Path(__file__).resolve()
        for parent in here.parents:
            candidates.append(parent / "town_engine")
            candidates.append(parent / "desktop" / "src-tauri" / "resources" / "town-engine")
            candidates.append(parent / "town-engine")
    for cand in candidates:
        if cand is not None and (cand / "make_video.py").exists():
            return cand
    return None


def _load_py_module(path: Path, name: str):
    if not path.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location(name, str(path))
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def _record(
    files_dir: Path,
    src: Optional[Path],
    kind: str,
    name: str,
    tags: List[str],
    notes: str,
    now: str,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    asset_id = uuid.uuid4().hex[:10]
    fname = ""
    mime = ""
    size = 0
    if src is not None and src.is_file():
        ext = src.suffix.lower()
        fname = f"{asset_id}{ext}"
        shutil.copyfile(src, files_dir / fname)
        mime = MIME_BY_EXT.get(ext, "application/octet-stream")
        size = (files_dir / fname).stat().st_size
    return {
        "id": asset_id,
        "name": name[:80],
        "kind": kind,
        "tags": tags[:12],
        "notes": notes[:600],
        "file": fname,
        "mime": mime,
        "size": size,
        "meta": meta or {},
        "created_at": now,
        "updated_at": now,
    }


def _load_sets_meta(engine: Path) -> Dict[str, Dict[str, Any]]:
    mod = _load_py_module(engine / "bounce" / "core" / "setinfo.py", "town_setinfo_seed")
    sets: Dict[str, Dict[str, Any]] = {}
    if mod and isinstance(getattr(mod, "SETS", None), dict):
        for k, v in mod.SETS.items():
            if isinstance(v, dict):
                sets[str(k)] = dict(v)
    setlib = engine / "bounce" / "render" / "setlib"
    if setlib.is_dir():
        for path in sorted(setlib.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                sets.setdefault(path.stem, data)
            except Exception:
                continue
    return sets


def _load_props_meta(engine: Path) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    mod = _load_py_module(engine / "bounce" / "core" / "propinfo.py", "town_propinfo_seed")
    if not mod:
        return {}, {}, {}
    return (
        dict(getattr(mod, "PROPS", {}) or {}),
        dict(getattr(mod, "SURFACES", {}) or {}),
        dict(getattr(mod, "SEATS", {}) or {}),
    )


def seed_items(engine: Path, files_dir: Path) -> List[Dict[str, Any]]:
    """Build catalogue records for characters, sets, props, creatures and SFX."""
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    items: List[Dict[str, Any]] = []
    files_dir.mkdir(parents=True, exist_ok=True)

    # 1. Personajes (avatars_classic/)
    specs_dir = engine / "avatars_classic"
    avatars = engine / "assets" / "avatars_classic"
    if avatars.is_dir():
        for folder in sorted(p for p in avatars.iterdir() if p.is_dir()):
            face = folder / "face.png"
            spec: Dict[str, Any] = {}
            spec_file = specs_dir / f"{folder.name}.json"
            if spec_file.exists():
                try:
                    spec = json.loads(spec_file.read_text(encoding="utf-8"))
                except Exception:
                    spec = {}
            role = str(spec.get("role") or "").strip()
            height = float(spec.get("height") or 1.0)
            notes = f"Personaje Town ({folder.name})" + (f" · {role}" if role else "")
            items.append(
                _record(
                    files_dir,
                    face if face.exists() else None,
                    "personaje",
                    folder.name,
                    ["town", "personaje", "adulto" if height >= 1.08 else "chico"],
                    notes,
                    now,
                    meta={
                        "engine_id": folder.name,
                        "source": "town",
                        "role": role,
                        "height": height,
                    },
                )
            )

    # 2. Escenas (setinfo + render/setlib/*.json)
    sets_meta = _load_sets_meta(engine)
    props_map, surfaces_map, seats_map = _load_props_meta(engine)
    gen_sets = engine / "assets" / "generated" / "sets"
    for set_id, info in sorted(sets_meta.items()):
        preview = gen_sets / set_id / "preview.png"
        use = str(info.get("use") or "")
        surface = str(info.get("surface") or "")
        set_seats = list((seats_map.get(set_id) or {}).keys())
        set_surfaces = list((surfaces_map.get(set_id) or {}).keys())
        label = SET_LABELS.get(set_id, set_id.replace("_", " ").capitalize())
        notes = f"Set «{set_id}»: {use or label}."
        if set_seats:
            notes += f" Asientos: {', '.join(set_seats)}."
        if set_surfaces:
            notes += f" Muebles: {', '.join(set_surfaces)}."
        items.append(
            _record(
                files_dir,
                preview if preview.exists() else None,
                "escena",
                label,
                ["town", "escena", set_id],
                notes,
                now,
                meta={
                    "engine_id": set_id,
                    "source": "town",
                    "use": use,
                    "surface": surface,
                    "seats": set_seats,
                    "surfaces": set_surfaces,
                },
            )
        )

    # 3. Props procedurales (propinfo.PROPS)
    for prop_id, pinfo in sorted(props_map.items()):
        hand = bool(pinfo.get("hand"))
        size = list(pinfo.get("size") or [])
        tags = ["town", "prop", "mano" if hand else "escenario"]
        notes = (
            f"Prop procedural «{prop_id}» ({'sostenible en mano' if hand else 'colocable en escena'}). "
            f"Tamaño aprox: {size}."
        )
        items.append(
            _record(
                files_dir,
                None,
                "prop",
                prop_id,
                tags,
                notes,
                now,
                meta={
                    "engine_id": prop_id,
                    "source": "town",
                    "hand": hand,
                    "size": size,
                },
            )
        )

    # 4. Criaturas del motor
    for creature in CREATURES:
        items.append(
            _record(
                files_dir,
                None,
                "prop",
                creature["name"],
                ["town", "criatura", creature["id"]],
                creature["notes"],
                now,
                meta={
                    "engine_id": creature["id"],
                    "source": "town",
                    "creature": True,
                },
            )
        )

    # 5. Modelos 3D extra en assets/models/
    models = engine / "assets" / "models"
    if models.is_dir():
        seen_models = set()
        for path in sorted(models.rglob("*")):
            if path.is_file() and path.suffix.lower() in (".glb", ".gltf", ".png"):
                key = path.parent.name
                if key in seen_models:
                    continue
                seen_models.add(key)
                items.append(
                    _record(
                        files_dir,
                        path,
                        "prop",
                        f"modelo_{key}",
                        ["town", "prop", "modelo3d"],
                        f"Modelo 3D del motor ({path.parent.name}/{path.name}).",
                        now,
                        meta={"engine_id": key, "source": "town", "model_dir": key},
                    )
                )

    # 6. Sonidos (assets/sfx/)
    sfx = engine / "assets" / "sfx"
    if sfx.is_dir():
        for path in sorted(sfx.rglob("*")):
            if path.is_file() and path.suffix.lower() in (".wav", ".mp3", ".ogg"):
                items.append(
                    _record(
                        files_dir,
                        path,
                        "sonido",
                        path.stem,
                        ["town", "sonido", "sfx"],
                        f"Efecto de sonido del motor ({path.name}).",
                        now,
                        meta={"engine_id": path.stem, "audio_role": "sfx", "source": "town"},
                    )
                )
    return items


SEED_MARKER = "town-seed-v2.json"


def _item_key(item: Dict[str, Any]) -> Tuple[str, str]:
    meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
    eng = str(meta.get("engine_id") or "").strip().lower()
    kind = str(item.get("kind") or "otro")
    if eng:
        return (kind, eng)
    return (kind, str(item.get("name") or "").strip().lower())


def seed_catalogue(assets_dir: Path) -> Dict[str, Any]:
    """Populate or upgrade `<assets_dir>/assets.json` with integrated engine assets."""
    assets_dir = Path(assets_dir)
    marker = assets_dir / SEED_MARKER
    if marker.exists():
        return {"seeded": 0}
    engine = bundled_engine_dir()
    if engine is None:
        return {"seeded": 0, "engine": ""}

    assets_dir.mkdir(parents=True, exist_ok=True)
    path = assets_dir / "assets.json"
    existing: List[Dict[str, Any]] = []
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            existing = data.get("items") if isinstance(data.get("items"), list) else []
        except Exception:
            existing = []

    fresh = seed_items(engine, assets_dir / "files")
    by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for it in existing:
        if not isinstance(it, dict):
            continue
        k = (str(it.get("kind") or ""), str(it.get("name") or "").strip().lower())
        by_key[_item_key(it)] = it
        by_key.setdefault(k, it)

    added = 0
    for cand in fresh:
        key = _item_key(cand)
        name_key = (str(cand.get("kind") or ""), str(cand.get("name") or "").strip().lower())
        match = by_key.get(key) or by_key.get(name_key)
        if match is not None:
            # Enrich v1 records with structured meta without overriding user edits/files.
            if not isinstance(match.get("meta"), dict) or not match["meta"]:
                match["meta"] = cand["meta"]
            # Clean up temporary file copied for duplicate cand if unused.
            if cand.get("file"):
                dup = assets_dir / "files" / cand["file"]
                if dup.exists():
                    dup.unlink()
        else:
            existing.append(cand)
            by_key[key] = cand
            added += 1

    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps({"version": 2, "items": existing}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp.replace(path)
    marker.write_text(json.dumps({"engine": str(engine), "added": added}), encoding="utf-8")
    return {"seeded": added, "engine": str(engine)}
