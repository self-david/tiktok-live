"""Asset catalogue: characters, scenes, props, creatures, SFX and music.

Every asset lives in `<assets_dir>/assets.json` (plus optional binary under
`files/`). On startup, `town_seed` indexes the integrated Town engine assets
and keeps metadata (`meta`) so the Roblox tab can pick cast, sets, props,
sound effects and background music directly from this catalogue.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from .town_seed import bundled_engine_dir, seed_catalogue
except ImportError:  # PyInstaller / direct script mode
    from core.logic.town_seed import bundled_engine_dir, seed_catalogue

KINDS = ["personaje", "escena", "prop", "sonido", "otro"]
MAX_FILE_BYTES = 25 * 1024 * 1024
MIME_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/ogg": "ogg",
    "model/gltf-binary": "glb",
    "application/octet-stream": "bin",
}

SKINS: Dict[str, str] = {
    "light": "#F5CDB0",
    "fair": "#EAB892",
    "tan": "#E0AC86",
    "brown": "#A0704B",
    "dark": "#6B4430",
    "yellow": "#F5CD30",
    "green": "#4B974B",
    "blue": "#6E99CA",
    "white": "#F2F3F3",
    "grey": "#A3A2A5",
}


def _text(value: Any, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _tags(value: Any) -> List[str]:
    if isinstance(value, str):
        parts = re.split(r"[,\n]", value)
    elif isinstance(value, (list, tuple)):
        parts = [str(item) for item in value]
    else:
        parts = []
    out: List[str] = []
    for item in parts:
        tag = _text(item, 30).lower()
        if tag and tag not in out:
            out.append(tag)
    return out[:12]


def _hex_rgb01(hex_color: str) -> List[float]:
    h = hex_color.lstrip("#")
    return [round(int(h[i : i + 2], 16) / 255.0, 4) for i in (0, 2, 4)]


class AssetService:
    """CRUD over assets.json, offline Roblox character mixer, and engine sync."""

    def __init__(self, assets_dir: Path) -> None:
        self.dir = Path(assets_dir)
        self.files = self.dir / "files"
        self.path = self.dir / "assets.json"
        self.files.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        try:
            seed_catalogue(self.dir)
        except Exception:
            pass

    # ------------------------------------------------------------- catalogue
    def _read(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return []
        items = data.get("items") if isinstance(data, dict) else data
        return [item for item in items or [] if isinstance(item, dict)]

    def _write(self, items: List[Dict[str, Any]]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"version": 2, "items": items}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    def list(self, kind: str = "", query: str = "", tag: str = "") -> List[Dict[str, Any]]:
        with self._lock:
            items = self._read()
        kind = _text(kind, 30)
        tag = _text(tag, 30).lower()
        query = _text(query, 80).lower()
        if kind:
            items = [item for item in items if item.get("kind") == kind]
        if tag:
            items = [
                item for item in items
                if tag in [str(t).lower() for t in (item.get("tags") or [])]
                or (isinstance(item.get("meta"), dict) and str(item["meta"].get("audio_role") or "").lower() == tag)
            ]
        if query:
            items = [
                item for item in items
                if query in " ".join(
                    [
                        item.get("name", ""),
                        item.get("notes", ""),
                        " ".join(item.get("tags") or []),
                        str((item.get("meta") or {}).get("engine_id") or ""),
                    ]
                ).lower()
            ]
        return sorted(items, key=lambda item: item.get("updated_at") or "", reverse=True)

    def get(self, asset_id: str) -> Dict[str, Any]:
        for item in self.list():
            if item.get("id") == asset_id:
                return item
        raise FileNotFoundError(asset_id)

    def catalog_context(self) -> Dict[str, Any]:
        """Structured view of available assets for the Roblox video pipeline."""
        items = self.list()
        characters: List[Dict[str, Any]] = []
        sets: List[Dict[str, Any]] = []
        props: List[Dict[str, Any]] = []
        creatures: List[Dict[str, Any]] = []
        music: List[Dict[str, Any]] = []
        sfx: List[Dict[str, Any]] = []

        for it in items:
            meta = it.get("meta") if isinstance(it.get("meta"), dict) else {}
            tags = [str(t).lower() for t in (it.get("tags") or [])]
            kind = it.get("kind")
            eng = str(meta.get("engine_id") or "").strip()
            if kind == "personaje":
                characters.append({
                    "id": it["id"],
                    "engine_id": eng or it["name"].lower(),
                    "name": it["name"],
                    "role": str(meta.get("role") or ""),
                    "height": float(meta.get("height") or 1.0),
                    "file": it.get("file") or "",
                })
            elif kind == "escena":
                sets.append({
                    "id": it["id"],
                    "engine_id": eng or it["name"].lower(),
                    "name": it["name"],
                    "use": str(meta.get("use") or it.get("notes") or ""),
                    "seats": list(meta.get("seats") or []),
                    "surfaces": list(meta.get("surfaces") or []),
                })
            elif kind == "prop":
                if meta.get("creature") or "criatura" in tags:
                    creatures.append({
                        "id": it["id"],
                        "engine_id": eng or it["name"].lower(),
                        "name": it["name"],
                        "notes": it.get("notes") or "",
                    })
                else:
                    props.append({
                        "id": it["id"],
                        "engine_id": eng or it["name"].lower(),
                        "name": it["name"],
                        "hand": bool(meta.get("hand")),
                    })
            elif kind == "sonido":
                role = str(meta.get("audio_role") or ("musica" if "musica" in tags else "sfx"))
                entry = {
                    "id": it["id"],
                    "engine_id": eng or it["name"].lower(),
                    "name": it["name"],
                    "file": it.get("file") or "",
                    "role": role,
                }
                if role == "musica":
                    music.append(entry)
                else:
                    sfx.append(entry)

        return {
            "characters": sorted(characters, key=lambda c: c["engine_id"]),
            "sets": sorted(sets, key=lambda s: s["engine_id"]),
            "props": sorted(props, key=lambda p: p["engine_id"]),
            "creatures": sorted(creatures, key=lambda c: c["engine_id"]),
            "music": music,
            "sfx": sfx,
        }

    # ------------------------------------------------------------------- CRUD
    def create(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        name = _text(payload.get("name"), 80)
        if not name:
            raise ValueError("El asset necesita un nombre.")
        kind = _text(payload.get("kind"), 30) or "otro"
        if kind not in KINDS:
            raise ValueError("Tipo de asset desconocido.")
        tags = _tags(payload.get("tags"))
        meta = dict(payload.get("meta")) if isinstance(payload.get("meta"), dict) else {}
        if kind == "sonido":
            role = _text(payload.get("audio_role") or meta.get("audio_role"), 20).lower()
            if role not in ("sfx", "musica"):
                role = "musica" if "musica" in tags else "sfx"
            meta["audio_role"] = role
            if role not in tags:
                tags = _tags([*tags, role])
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        item = {
            "id": uuid.uuid4().hex[:10],
            "name": name,
            "kind": kind,
            "tags": tags,
            "notes": _text(payload.get("notes"), 600),
            "file": "",
            "mime": "",
            "size": 0,
            "meta": meta,
            "created_at": now,
            "updated_at": now,
        }
        data_url = payload.get("data_url")
        if data_url:
            item.update(self._save_file(item["id"], data_url))
        with self._lock:
            items = self._read()
            items.append(item)
            self._write(items)
        return item

    def update(self, asset_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            items = self._read()
            for index, item in enumerate(items):
                if item.get("id") != asset_id:
                    continue
                name = _text(payload.get("name"), 80)
                if name:
                    item["name"] = name
                kind = _text(payload.get("kind"), 30)
                if kind:
                    if kind not in KINDS:
                        raise ValueError("Tipo de asset desconocido.")
                    item["kind"] = kind
                if "tags" in payload:
                    item["tags"] = _tags(payload.get("tags"))
                if "notes" in payload:
                    item["notes"] = _text(payload.get("notes"), 600)
                meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
                if isinstance(payload.get("meta"), dict):
                    meta.update(payload["meta"])
                if item.get("kind") == "sonido":
                    role = _text(payload.get("audio_role") or meta.get("audio_role"), 20).lower()
                    if role in ("sfx", "musica"):
                        meta["audio_role"] = role
                        tags = [t for t in (item.get("tags") or []) if t not in ("sfx", "musica")]
                        item["tags"] = _tags([*tags, role])
                item["meta"] = meta
                data_url = payload.get("data_url")
                if data_url:
                    self._remove_file(item.get("file"))
                    item.update(self._save_file(asset_id, data_url))
                item["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                items[index] = item
                self._write(items)
                return item
        raise FileNotFoundError(asset_id)

    def delete(self, asset_id: str) -> bool:
        with self._lock:
            items = self._read()
            kept = []
            removed: Optional[Dict[str, Any]] = None
            for item in items:
                if item.get("id") == asset_id:
                    removed = item
                else:
                    kept.append(item)
            if removed is None:
                return False
            self._remove_file(removed.get("file"))
            self._write(kept)
            return True

    # ------------------------------------------------- offline character mixer
    def character_options(self, engine_root: Optional[Path] = None) -> Dict[str, Any]:
        root = engine_root or bundled_engine_dir()
        cast: List[str] = []
        if root and (root / "assets" / "avatars_classic").is_dir():
            cast = sorted(
                p.name for p in (root / "assets" / "avatars_classic").iterdir()
                if p.is_dir() and (p / "avatar.json").exists()
            )
        return {"cast": cast, "skins": SKINS}

    def create_character(
        self, payload: Dict[str, Any], engine_root: Optional[Path] = None
    ) -> Dict[str, Any]:
        """Build a real R6 Roblox character offline from bundled avatars."""
        root = engine_root or bundled_engine_dir()
        if not root:
            raise RuntimeError("El motor integrado de Town no está disponible.")
        avatars_dir = root / "assets" / "avatars_classic"
        specs_dir = root / "avatars_classic"

        raw_name = _text(payload.get("name"), 30).lower()
        name = re.sub(r"[^a-z0-9_]+", "_", raw_name).strip("_")
        if not name or not re.fullmatch(r"[a-z][a-z0-9_]{1,24}", name):
            raise ValueError("El nombre del personaje debe usar letras minúsculas, números o '_' (mínimo 2 caracteres).")

        like = _text(payload.get("like") or "ben", 30).lower()
        base_dir = avatars_dir / like
        if not (base_dir / "avatar.json").exists():
            raise ValueError(f"No existe el personaje base '{like}'.")

        shirt_from = _text(payload.get("shirt_from") or like, 30).lower()
        pants_from = _text(payload.get("pants_from") or like, 30).lower()
        hair_from = _text(payload.get("hair_from") or like, 30).lower()
        bald = bool(payload.get("bald"))
        role = _text(payload.get("role"), 120)
        try:
            height = max(0.8, min(1.35, float(payload.get("height") or 1.0)))
        except (TypeError, ValueError):
            height = 1.0

        skin_raw = _text(payload.get("skin"), 30).lower()
        skin_hex = SKINS.get(skin_raw, skin_raw if re.fullmatch(r"#[0-9a-f]{6}", skin_raw) else "")

        for src_name in (shirt_from, pants_from, *( () if bald else (hair_from,) )):
            if not (avatars_dir / src_name / "avatar.json").exists():
                raise ValueError(f"No existe el personaje fuente '{src_name}'.")

        dst_dir = avatars_dir / name
        dst_dir.mkdir(parents=True, exist_ok=True)

        avatar_data = json.loads((base_dir / "avatar.json").read_text(encoding="utf-8"))
        avatar_data["name"] = name
        avatar_data["height"] = round(height, 2)

        parts = avatar_data.get("parts") or {}
        if shirt_from == pants_from:
            src_body = avatars_dir / shirt_from / "body.png"
            if src_body.exists():
                shutil.copyfile(src_body, dst_dir / "body.png")
            for pname in ("Torso", "Left Arm", "Right Arm", "Left Leg", "Right Leg"):
                if pname in parts:
                    parts[pname]["texture"] = "body.png"
        else:
            # rbx_import treats "body.png" and "limb_*" as body textures.
            shirt_body = avatars_dir / shirt_from / "body.png"
            pants_body = avatars_dir / pants_from / "body.png"
            if shirt_body.exists():
                shutil.copyfile(shirt_body, dst_dir / "limb_shirt.png")
            if pants_body.exists():
                shutil.copyfile(pants_body, dst_dir / "limb_pants.png")
            for pname in ("Torso", "Left Arm", "Right Arm"):
                if pname in parts:
                    parts[pname]["texture"] = "limb_shirt.png"
            for pname in ("Left Leg", "Right Leg"):
                if pname in parts:
                    parts[pname]["texture"] = "limb_pants.png"

        # Face + skin
        face_src = avatars_dir / like / "face.png"
        face_data_url = payload.get("face_data_url")
        if face_data_url:
            saved_face = self._decode_image(face_data_url)
            (dst_dir / "face.png").write_bytes(saved_face)
        elif face_src.exists():
            shutil.copyfile(face_src, dst_dir / "face.png")
        if "Head" in parts:
            parts["Head"]["texture"] = "face.png"
            if skin_hex:
                parts["Head"]["color"] = _hex_rgb01(skin_hex)

        # Accessories (hair / hats)
        if bald:
            avatar_data["accessories"] = []
        else:
            hair_data = json.loads((avatars_dir / hair_from / "avatar.json").read_text(encoding="utf-8"))
            accs = list(hair_data.get("accessories") or [])
            avatar_data["accessories"] = accs
            for acc in accs:
                tex = acc.get("texture")
                if tex:
                    src_tex = avatars_dir / hair_from / tex
                    if src_tex.exists():
                        shutil.copyfile(src_tex, dst_dir / tex)

        (dst_dir / "avatar.json").write_text(
            json.dumps(avatar_data, ensure_ascii=False), encoding="utf-8"
        )

        # Keep spec JSON in avatars_classic/<name>.json as well.
        specs_dir.mkdir(parents=True, exist_ok=True)
        base_spec_path = specs_dir / f"{like}.json"
        spec = json.loads(base_spec_path.read_text(encoding="utf-8")) if base_spec_path.exists() else {}
        spec["name"] = name
        spec["height"] = round(height, 2)
        if role:
            spec["role"] = role
        if skin_hex:
            spec["body_colors"] = {
                k: skin_hex
                for k in ("head", "torso", "left_arm", "right_arm", "left_leg", "right_leg")
            }
        (specs_dir / f"{name}.json").write_text(
            json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        # Register / update catalogue item in assets.json with face thumbnail.
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        tags = ["custom", "personaje", "adulto" if height >= 1.08 else "chico"]
        notes = f"Personaje Roblox personalizado ({name}, base {like}, camisa {shirt_from}, pantalón {pants_from})"
        if role:
            notes += f" · {role}"
        meta = {
            "engine_id": name,
            "source": "custom",
            "like": like,
            "shirt_from": shirt_from,
            "pants_from": pants_from,
            "hair_from": "" if bald else hair_from,
            "skin": skin_hex,
            "role": role,
            "height": round(height, 2),
        }

        face_file = dst_dir / "face.png"
        with self._lock:
            items = self._read()
            existing = next(
                (
                    it for it in items
                    if it.get("kind") == "personaje"
                    and (
                        str((it.get("meta") or {}).get("engine_id") or "").lower() == name
                        or str(it.get("name") or "").lower() == name
                    )
                ),
                None,
            )
            if existing is not None:
                self._remove_file(existing.get("file"))
                asset_id = existing["id"]
                existing.update({
                    "name": name,
                    "tags": tags,
                    "notes": notes[:600],
                    "meta": meta,
                    "updated_at": now,
                })
                if face_file.exists():
                    fname = f"{asset_id}.png"
                    shutil.copyfile(face_file, self.files / fname)
                    existing.update({"file": fname, "mime": "image/png", "size": (self.files / fname).stat().st_size})
                self._write(items)
                return existing

            asset_id = uuid.uuid4().hex[:10]
            fname = ""
            mime = ""
            size = 0
            if face_file.exists():
                fname = f"{asset_id}.png"
                shutil.copyfile(face_file, self.files / fname)
                mime = "image/png"
                size = (self.files / fname).stat().st_size
            item = {
                "id": asset_id,
                "name": name,
                "kind": "personaje",
                "tags": tags,
                "notes": notes[:600],
                "file": fname,
                "mime": mime,
                "size": size,
                "meta": meta,
                "created_at": now,
                "updated_at": now,
            }
            items.append(item)
            self._write(items)
            return item

    # ------------------------------------------------------------------ files
    @staticmethod
    def _decode_image(data_url: str) -> bytes:
        text = str(data_url or "")
        if not text.startswith("data:image/") or "," not in text:
            raise ValueError("La cara debe ser una imagen válida.")
        _, encoded = text.split(",", 1)
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("La imagen supera los 25 MB.")
        return raw

    def _save_file(self, asset_id: str, data_url: str) -> Dict[str, Any]:
        text = str(data_url or "")
        if not text.startswith("data:") or "," not in text:
            raise ValueError("Archivo inválido.")
        header, encoded = text.split(",", 1)
        mime = header[5:].split(";", 1)[0].lower() or "application/octet-stream"
        if not (
            mime.startswith(("image/", "audio/"))
            or mime in ("model/gltf-binary", "application/octet-stream")
        ):
            raise ValueError("Solo se aceptan imágenes, audio o modelos.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("El archivo no se pudo leer.")
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("El archivo supera los 25 MB.")
        ext = MIME_EXT.get(mime) or (mime.rsplit("/", 1)[-1][:5] if "/" in mime else "bin")
        ext = re.sub(r"[^a-z0-9]", "", ext.lower()) or "bin"
        name = f"{asset_id}.{ext}"
        (self.files / name).write_bytes(raw)
        return {"file": name, "mime": mime, "size": len(raw)}

    def _remove_file(self, name: Any) -> None:
        safe = str(name or "")
        if re.fullmatch(r"[A-Za-z0-9]{1,40}\.[a-z0-9]{1,6}", safe):
            path = self.files / safe
            if path.exists():
                path.unlink()

    def file_path(self, name: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9]{1,40}\.[a-z0-9]{1,6}", name or ""):
            raise FileNotFoundError(name)
        path = self.files / name
        if not path.exists():
            raise FileNotFoundError(name)
        return path
