"""Roblox town videos: multi-agent Ollama pipeline + integrated Town engine.

Builds vertical "En este pueblo todos..." Shorts (45-60 s) and full stories
(90-120 s) using the local Ollama models and the integrated Town engine:

    1. Arquitecto -> premise, rule, loophole, 4-role cast, beat outline
    2. Guionista  -> beat-by-beat Spanish lines (4-12 words, 4.3 wps) + scorecard
    3. Director   -> batch staging into plan.json (sets, props, creatures, poses,
                     shots, followers, sfx) using the active Assets catalogue
    4. Validador  -> `make_video.py check` + deterministic/AI auto-repair loop
    5. Render     -> Preview (540x960 + contact sheets) -> Final (1080x1920)
"""
from __future__ import annotations

import base64
import binascii
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from .ai import (
        chat_json,
        gemini_model_ids,
        get_json,
        groq_model_ids,
        pick_provider_model,
        provider_model_ids,
    )
    from .supertonic import default_model_dir as supertonic_models_dir, is_ready as supertonic_ready
except ImportError:  # PyInstaller / direct script mode
    from core.logic.ai import (
        chat_json,
        gemini_model_ids,
        get_json,
        groq_model_ids,
        pick_provider_model,
        provider_model_ids,
    )
    from core.logic.supertonic import default_model_dir as supertonic_models_dir, is_ready as supertonic_ready

WORDS_PER_SECOND = 4.3
MAX_SECONDS = 150
MIN_SECONDS = 15
DIRECTOR_BATCH_SIZE = 5

SPANISH_VOICES: List[Dict[str, str]] = [
    {"id": "es-MX-DaliaNeural", "label": "Dalia · México (Femenina)"},
    {"id": "es-MX-JorgeNeural", "label": "Jorge · México (Masculina)"},
    {"id": "es-AR-TomasNeural", "label": "Tomás · Argentina (Masculina)"},
    {"id": "es-AR-ElenaNeural", "label": "Elena · Argentina (Femenina)"},
    {"id": "es-ES-AlvaroNeural", "label": "Álvaro · España (Masculina)"},
    {"id": "es-ES-ElviraNeural", "label": "Elvira · España (Femenina)"},
    {"id": "es-CO-GonzaloNeural", "label": "Gonzalo · Colombia (Masculina)"},
    {"id": "es-CL-LorenzoNeural", "label": "Lorenzo · Chile (Masculina)"},
    {"id": "sc-F1", "label": "F1 · Supertonic local (Femenina)"},
    {"id": "sc-F2", "label": "F2 · Supertonic local (Femenina)"},
    {"id": "sc-F3", "label": "F3 · Supertonic local (Femenina)"},
    {"id": "sc-F4", "label": "F4 · Supertonic local (Femenina)"},
    {"id": "sc-F5", "label": "F5 · Supertonic local (Femenina)"},
    {"id": "sc-M1", "label": "M1 · Supertonic local (Masculina)"},
    {"id": "sc-M2", "label": "M2 · Supertonic local (Masculina)"},
    {"id": "sc-M3", "label": "M3 · Supertonic local (Masculina)"},
    {"id": "sc-M4", "label": "M4 · Supertonic local (Masculina)"},
    {"id": "sc-M5", "label": "M5 · Supertonic local (Masculina)"},
]


def voice_label(voice_id: str) -> str:
    """Readable name of a voice id, for the progress text."""
    for v in SPANISH_VOICES:
        if v["id"] == voice_id:
            return v["label"]
    return voice_id or "voz gratuita"


def voice_progress(line: str) -> Optional[Tuple[str, str, int]]:
    """Read one line of the town voice stage: (title, detail, percent), or None if nothing changed."""
    low = line.lower()
    if "downloading" in low and "supertonic" in low:
        return ("Bajando el modelo de voz…",
                "Voz: bajando el modelo local (~400 MB, solo la primera vez)…", 18)
    if "voice made" in low:
        return "Alineando palabras…", "Voz: audio listo · alineando palabras…", 24
    if "words" in low and "final" in low:
        return "Voz alineada", "Voz alineada (%s)" % line.strip()[:80], 29
    return None

MODES: List[Dict[str, Any]] = [
    {
        "id": "short",
        "label": "Short rápido (45-60 s)",
        "default_seconds": 45,
        "min_beats": 12,
        "max_beats": 20,
        "brief": "Gancho inmediato, 1-2 ejemplos del pueblo, conflicto personal / trampa y callback final.",
    },
    {
        "id": "full",
        "label": "Historia completa (90-120 s)",
        "default_seconds": 95,
        "min_beats": 24,
        "max_beats": 36,
        "brief": (
            "Estructura viral completa de 10 pasos: gancho fatal, 2-4 ejemplos del mundo, "
            "yo en desventaja, loophole a los ~30s, ser querido en peligro, villano con rostro, "
            "escalada con tensión, revelación, clímax de acción con el loophole y callback."
        ),
    },
]

TEMPLATES: List[Dict[str, str]] = [
    {
        "id": "regla",
        "label": "Regla absurda",
        "brief": (
            "Una regla ridícula pero obligatoria en el pueblo: si no la cumplís, "
            "pasa algo visible y permanente. El humor sale de lo normal que es para todos."
        ),
    },
    {
        "id": "costumbre",
        "label": "Costumbre macabra",
        "brief": (
            "Una costumbre inquietante que el pueblo repite cada día como si fuera "
            "rutina: un saludo, una fila, una puerta que se abre a la misma hora."
        ),
    },
    {
        "id": "prohibicion",
        "label": "Prohibición silenciosa",
        "brief": (
            "Algo prohibido que nadie nombra. Quien lo hace desaparece o cambia, "
            "y los vecinos siguen la vida como si no hubiera pasado nada."
        ),
    },
]

DEFAULT_CAST = [
    "red", "mia", "jax", "nora", "theo", "zoe", "ben", "kai", "lily", "remy",
    "tess", "skye", "rosa", "milo", "ivy", "dex", "mom", "dad", "teacher",
    "principal", "mayor", "grandma", "doctor", "gary", "pizza_guy", "holly",
    "fogg", "pip", "lunchlady", "santa", "mrsclaus", "dad_rain", "doctor_suit",
]
CAST_ALIASES = {"leo": "red"}

SETS: Dict[str, str] = {
    "school_front": "calle frente a la escuela, vereda, bus",
    "school_hall": "pasillo de escuela con casilleros",
    "school_hall_night": "pasillo de escuela de noche",
    "cafeteria": "comedor escolar",
    "driveway": "casa, patio y entrada",
    "bedroom": "cuarto con espejo y cama",
    "park": "parque o plaza con bancos",
    "playground": "patio de juegos con arenero y tobogán",
    "dining_room": "comedor familiar con mesa y sillas",
    "doctor_office": "consultorio médico",
    "map_room": "sala de mapas con escritorio",
    "north_pole": "taller navideño con nieve",
    "maze_gate": "plaza del gran portón del laberinto",
    "maze_hall": "pasillo largo entre muros de piedra",
    "maze_deadend": "callejón sin salida con puerta chica",
    "maze_exit": "salida del laberinto con pizzería",
    "maze_aerial": "vista aérea del pueblo rodeado por el laberinto",
    "baseplate": "mundo Roblox base",
    "baseplate_night": "mundo Roblox base de noche",
}

VALID_SEATS_BY_SET: Dict[str, Tuple[str, ...]] = {
    "dining_room": ("chair1", "chair2", "chair3", "chair4", "chair5"),
    "park": ("bench1", "bench2", "bench3", "bench4"),
    "school_front": ("bench",),
    "bedroom": ("bed",),
    "map_room": ("chair",),
}

VALID_VERBS = {
    "walk", "run", "scurry", "carry", "fall", "fall_back", "drop", "sink",
    "pop", "slide", "backwards", "get_up", "help_up", "jump", "hop", "pose",
    "look", "nod", "shock", "wave", "point", "face", "turn", "alive", "hide",
    "show", "hold", "sit", "stand", "lie", "sleep", "eat", "ride", "give",
    "hug", "high_five", "draw", "scoop", "bug", "cure", "fly", "land",
    "turkey", "unturkey", "rock_race",
}

VALID_FACES = {
    "angry", "blank", "blushing", "cry", "dizzy", "evil", "furious", "grin",
    "happy", "joy", "love", "neutral", "pain", "sad", "scream", "shock",
    "sleep", "smug", "sob", "sus", "talk", "teary", "terror", "worried",
}

FACE_ALIASES = {"confused": "sus", "scared": "terror", "afraid": "terror", "surprised": "shock"}

VALID_POSES = {
    "neutral", "rest", "point", "both_arms_up", "hands_on_head", "hands_on_face",
    "shrug", "arms_crossed", "hold_forward", "scrub", "headscrub", "cover",
    "hips", "facepalm", "think", "flex_r", "flex_l", "wave", "ta-da", "tada", "carry",
}

POSE_ALIASES = {
    "shock": "hands_on_head",
    "scared": "hands_on_face",
    "cheer": "both_arms_up",
    "laugh": "both_arms_up",
    "sad": "facepalm",
    "angry": "hips",
}

VALID_HAND_PROPS = {
    "controller", "mug", "knife", "soda", "toothbrush", "ticket", "remote",
    "cookie", "pizza_slice", "homework", "phone", "camera", "pizza_box",
    "tray", "marker", "pool_noodle", "oven_mitt", "mailbag", "map_paper",
    "pizza_box_open",
}

VALID_PLACE_PROPS = {
    "lamp", "lamp_broken", "mud", "cookie_jar", "plates_broken", "plate_stack",
    "pizza_box", "nest", "night_light", "homework_desk", "console", "skateboard",
    "bike", "swing_set", "bleachers", "stairs", "remote_floor", "microphone",
    "soccer_ball", "cereal_bowl", "wedding_arch", "rocking_chair", "shelf_photo",
    "sandbox", "slide", "jungle_gym", "exam_bed", "medical_cabinet",
    "statue_broken", "puddle", "fallen_slab", "map_stack", "map_pile",
    "finish_ribbon", "door_leaf",
}

VALID_CREATURES = {
    "turkey", "pigeon", "beetle", "ladybug", "firefly", "cootie", "queen", "gatekeeper",
}

VALID_SFX = {"sparkle", "ding", "boing", "rise", "thud", "fire_alarm"}

SET_HINTS = [
    (("cafeteria", "comedor", "almuerzo", "lunch", "bandeja"), "cafeteria"),
    (("desayuno", "cena", "mesa", "silla", "galleta"), "dining_room"),
    (("pasillo", "lockers", "casilleros", "hallway", "clase"), "school_hall"),
    (("escuela", "colegio", "school", "bus", "autobus", "colectivo"), "school_front"),
    (("cuarto", "habitacion", "cama", "espejo", "dormitorio", "bedroom"), "bedroom"),
    (("casa", "patio", "entrada", "jardin", "driveway", "cochera"), "driveway"),
    (("arenero", "tobogan", "columpio", "recreo", "playground"), "playground"),
    (("parque", "plaza", "park", "banco"), "park"),
    (("doctor", "medico", "clinica", "consultorio", "hospital"), "doctor_office"),
    (("mapa", "mapas", "escritorio"), "map_room"),
    (("laberinto", "muro", "guardian", "porton"), "maze_hall"),
]

# Spanish/English keyword -> minimal deterministic evidence when `PICTURE` fails.
PICTURE_REPAIRS: List[Tuple[Tuple[str, ...], Dict[str, Any]]] = [
    (("telefono", "celular", "celu", "movil", "phone", "selfie"), {"do": "hold", "item": "phone"}),
    (("camara", "foto", "fotos", "camera", "photo"), {"do": "hold", "item": "camera"}),
    (("control", "mando", "joystick", "controller"), {"do": "hold", "item": "controller"}),
    (("pizza", "porcion"), {"do": "hold", "item": "pizza_slice"}),
    (("galleta", "galletas", "galletita", "cookie"), {"do": "eat", "item": "cookie"}),
    (("gaseosa", "refresco", "bebida", "soda", "lata"), {"do": "hold", "item": "soda"}),
    (("cafe", "taza", "mug"), {"do": "hold", "item": "mug"}),
    (("tarea", "cuaderno", "carpeta", "homework"), {"do": "hold", "item": "homework"}),
    (("cuchillo", "knife"), {"do": "hold", "item": "knife"}),
    (("cepillo", "dientes", "toothbrush"), {"do": "hold", "item": "toothbrush"}),
    (("boleto", "ticket"), {"do": "hold", "item": "ticket"}),
    (("remoto", "remote"), {"do": "hold", "item": "remote"}),
    (("marcador", "plumon", "fibra", "marker"), {"do": "hold", "item": "marker"}),
    (("mapa", "mapas", "map"), {"do": "hold", "item": "map_paper"}),
    (("bici", "bicicleta", "bike", "bicycle"), {"prop": "bike"}),
    (("patineta", "skate", "skateboard"), {"prop": "skateboard"}),
    (("pelota", "balon", "futbol", "soccer"), {"prop": "soccer_ball"}),
    (("lampara", "lamp"), {"prop": "lamp"}),
    (("barro", "lodo", "mud"), {"prop": "mud"}),
    (("charco", "puddle"), {"prop": "puddle"}),
    (("microfono", "mic", "anuncio", "announcements"), {"prop": "microphone"}),
    (("tele", "televisor", "television", "tv"), {"prop": "console"}),
    (("cereal", "desayuno", "breakfast"), {"prop": "cereal_bowl"}),
    (("escalera", "escaleras", "escalones", "stairs"), {"prop": "stairs"}),
    (("tobogan", "slide"), {"prop": "slide"}),
    (("arenero", "arena", "sandbox"), {"prop": "sandbox"}),
    (("columpio", "columpios", "hamaca", "swing"), {"prop": "swing_set"}),
    (("cayo", "caer", "caen", "caia", "tropezo", "fall", "fell"), {"do": "fall"}),
    (("salto", "saltar", "brinco", "jump"), {"do": "jump"}),
    (("hundio", "hunde", "hundirse", "sink"), {"do": "sink", "to": 1.4}),
    (("corrio", "corriendo", "corren", "correr", "run"), {"do": "run"}),
    (("saludo", "saludar", "wave"), {"do": "wave"}),
    (("senalo", "apunto", "point"), {"do": "point"}),
    (("abrazo", "abrazar", "abrazaron", "hug"), {"do": "hug"}),
    (("choco", "chocaron", "high-five"), {"do": "high_five"}),
    (("volo", "volando", "volar", "vuela", "fly"), {"do": "fly", "h": 4.5}),
    (("durmio", "dormido", "duerme", "dormir", "sleep"), {"do": "face", "face": "sleep"}),
    (("lloro", "llorando", "lagrimas", "cry"), {"do": "face", "face": "cry"}),
    (("rio", "riendo", "risa", "laugh"), {"do": "face", "face": "joy"}),
    (("estatua", "statue"), {"prop": "statue_broken"}),
    (("puerta", "puertas", "door"), {"prop": "door_leaf"}),
    (("muro", "muros", "pared", "paredes", "wall", "walls"), {"prop": "maze_slab"}),
    (("plato", "platos", "plate", "plates"), {"prop": "plate_stack"}),
    (("medico", "doctor", "clinica", "consultorio", "hospital"), {"set": "doctor_office"}),
    (("casa", "hogar", "entrada", "driveway", "house", "home"), {"set": "driveway"}),
    (("grito", "grita", "sorpresa", "asombro", "gasp"), {"do": "shock"}),
    (("antena", "antenas", "antennae"), {"do": "bug", "to": 2}),
    (("gigante", "guardian", "gatekeeper"), {"creature": "gatekeeper", "scale": 3.0}),
    (("multitud", "seguidores", "gente", "crowd", "followers"), {"life": [6, 3]}),
    (("autobus", "colectivo", "micro", "bus"), {"bus": "w2", "set": "school_front"}),
]

STORY_STUB = (
    'import os\nimport sys\n'
    'sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))\n'
    'import plan_story  # noqa: E402\n'
    'FPS, SEGMENTS, frames_of, build = plan_story.load(os.path.dirname(os.path.abspath(__file__)))\n'
)


def _text(value: Any, limit: int = 600) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _plain(value: Any) -> str:
    text = unicodedata.normalize("NFKD", _text(value, 600))
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def _slug(value: str, limit: int = 40) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", _plain(value)).strip("-")
    return (text[:limit].strip("-") or "video")


def _seconds(value: Any, mode: str = "short") -> int:
    default = 95 if mode == "full" else 45
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        number = default
    return max(MIN_SECONDS, min(MAX_SECONDS, number))


def _words_for(seconds: int) -> int:
    return int(round(seconds * WORDS_PER_SECOND))


def _lines(raw: Any, limit: int = 40) -> List[str]:
    if isinstance(raw, str):
        parts = re.split(r"(?<=[.!?])\s+|\n+", raw)
    elif isinstance(raw, (list, tuple)):
        parts = [str(item) for item in raw]
    else:
        parts = []
    out = [_text(item, 240) for item in parts if _text(item, 240)]
    return out[:limit]


def set_for(*parts: Any) -> str:
    haystack = _plain(" ".join(_text(part, 400) for part in parts))
    for words, name in SET_HINTS:
        if any(word in haystack for word in words):
            return name
    return "baseplate"


class RobloxVideoService:
    """Multi-agent Ollama script/staging pipeline + Town engine check & render."""

    def __init__(
        self,
        videos_dir: Path,
        ai: Any,
        town_engine_dir: Any = None,
        assets: Any = None,
        templates_path: Any = None,
    ) -> None:
        self.dir = Path(videos_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ai = ai
        self.assets = assets
        self.templates_path = Path(templates_path) if templates_path else self.dir / "templates.json"
        self.town_engine_dir = Path(town_engine_dir) if town_engine_dir else None
        self._lock = threading.Lock()
        self._state: Dict[str, Any] = self._empty_state()
        self._blender_lock = threading.Lock()
        self._blender_job: Dict[str, Any] = {
            "running": False,
            "status": "idle",
            "percent": 0,
            "error": None,
        }

    @staticmethod
    def _empty_state() -> Dict[str, Any]:
        return {
            "running": False,
            "phase": "",
            "tab": "",
            "step": "",
            "label": "",
            "detail": "",
            "percent": 0,
            "started": 0.0,
            "elapsed_s": 0.0,
            "video_id": None,
            "error": None,
            "log": [],
        }

    @staticmethod
    def _default_stages() -> Dict[str, Dict[str, Any]]:
        return {
            "idea": {
                "status": "idle",
                "step": "",
                "detail": "Sin guardar",
                "percent": 0,
                "started_at": 0.0,
                "ended_at": 0.0,
                "elapsed_s": 0.0,
                "error": "",
            },
            "guion": {
                "status": "idle",
                "step": "",
                "detail": "Pendiente",
                "percent": 0,
                "started_at": 0.0,
                "ended_at": 0.0,
                "elapsed_s": 0.0,
                "error": "",
            },
            "render": {
                "status": "idle",
                "step": "",
                "detail": "Sin validar",
                "percent": 0,
                "started_at": 0.0,
                "ended_at": 0.0,
                "elapsed_s": 0.0,
                "error": "",
            },
        }

    # --------------------------------------------------------------- catalog
    def _catalog(self) -> Dict[str, Any]:
        if self.assets is not None:
            try:
                return self.assets.catalog_context()
            except Exception:
                pass
        return {
            "characters": [{"engine_id": c, "name": c, "role": "", "height": 1.0} for c in DEFAULT_CAST],
            "sets": [{"engine_id": k, "name": v, "use": v, "seats": [], "surfaces": []} for k, v in SETS.items()],
            "props": [{"engine_id": p, "name": p, "hand": p in VALID_HAND_PROPS} for p in sorted(VALID_HAND_PROPS | VALID_PLACE_PROPS)],
            "creatures": [{"engine_id": c, "name": c, "notes": ""} for c in sorted(VALID_CREATURES)],
            "music": [],
            "sfx": [{"engine_id": s, "name": s} for s in sorted(VALID_SFX)],
        }

    def _valid_cast_ids(self, catalog: Optional[Dict[str, Any]] = None) -> List[str]:
        cat = catalog or self._catalog()
        ids = [str(c.get("engine_id") or "").lower() for c in cat.get("characters") or [] if c.get("engine_id")]
        for c in DEFAULT_CAST:
            if c not in ids:
                ids.append(c)
        return ids

    def _valid_set_ids(self, catalog: Optional[Dict[str, Any]] = None) -> List[str]:
        cat = catalog or self._catalog()
        ids = [str(s.get("engine_id") or "") for s in cat.get("sets") or [] if s.get("engine_id")]
        for s in SETS:
            if s not in ids:
                ids.append(s)
        return ids

    # ----------------------------------------------------------------- status
    def status(self) -> Dict[str, Any]:
        with self._lock:
            state = {**self._state, "log": list(self._state["log"])}
        if state.get("running") and state.get("started"):
            state["elapsed_s"] = round(max(0.0, time.time() - float(state["started"])), 1)
        models = self.installed_models()
        cat = self._catalog()
        state.update(
            {
                "dir": str(self.dir),
                "count": len(self.list()),
                "models": models,
                "model": self.default_model(models),
                "templates": self.templates(),
                "modes": MODES,
                "voices": SPANISH_VOICES,
                "supertonic_ready": supertonic_ready(),
                "sets": {s["engine_id"]: s.get("use") or s.get("name") for s in cat.get("sets") or []},
                "cast": [c["engine_id"] for c in cat.get("characters") or []] or DEFAULT_CAST,
                "characters": cat.get("characters") or [],
                "music": cat.get("music") or [],
                "props": cat.get("props") or [],
                "creatures": cat.get("creatures") or [],
                "engine": self.town_status(),
            }
        )
        return state

    # ------------------------------------------------------------------ town
    def _bundled_candidates(self) -> List[Path]:
        appdata_target = (Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "town-engine").resolve()
        candidates: List[Path] = []
        env = os.getenv("TOWN_ENGINE_DIR")
        if env:
            candidates.append(Path(env))
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            candidates += [
                exe_dir.parent / "town-engine",
                exe_dir / "town-engine",
                exe_dir / "resources" / "town-engine",
                exe_dir.parent / "resources" / "town-engine",
            ]
        if self.town_engine_dir:
            try:
                if self.town_engine_dir.resolve() != appdata_target:
                    candidates.append(self.town_engine_dir)
            except OSError:
                candidates.append(self.town_engine_dir)
        if not getattr(sys, "frozen", False):
            here = Path(__file__).resolve()
            for parent in here.parents:
                candidates.append(parent / "town_engine")
                candidates.append(parent / "desktop" / "src-tauri" / "resources" / "town-engine")
        out: List[Path] = []
        for cand in candidates:
            if cand not in out:
                out.append(cand)
        return out

    def _town_candidates(self) -> List[Path]:
        candidates: List[Path] = []
        if getattr(sys, "frozen", False):
            appdata = Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "town-engine"
            candidates.append(appdata)
        candidates += self._bundled_candidates()
        out: List[Path] = []
        for cand in candidates:
            if cand not in out:
                out.append(cand)
        return out

    def _bundled_root(self) -> Optional[Path]:
        for cand in self._bundled_candidates():
            if (cand / "make_video.py").exists():
                return cand
        return None

    def _town_root(self) -> Optional[Path]:
        if getattr(sys, "frozen", False):
            writable = self._writable_town_root()
            if writable and (writable / "make_video.py").exists():
                return writable
        for cand in self._town_candidates():
            if (cand / "make_video.py").exists():
                return cand
        return None

    @staticmethod
    def _read_version_marker(root: Optional[Path]) -> str:
        if not root:
            return ""
        marker = root / ".engine-version"
        try:
            return marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
        except OSError:
            return ""

    @staticmethod
    def _sync_engine_tree(src: Path, dst: Path) -> None:
        preserve_dirs = {"clips"}
        preserve_files = {"settings.json", "keys.env"}
        for root_str, dirnames, filenames in os.walk(src):
            rel = Path(root_str).relative_to(src)
            dirnames[:] = [
                d for d in dirnames
                if d not in ("__pycache__", ".venv", ".git")
                and not (rel == Path("bounce") and d in preserve_dirs)
            ]
            target_dir = dst / rel
            target_dir.mkdir(parents=True, exist_ok=True)
            for fname in filenames:
                if fname.endswith(".pyc") or fname in preserve_files:
                    continue
                sfile = Path(root_str) / fname
                dfile = target_dir / fname
                if (
                    rel.parts[:2] in (("assets", "avatars_classic"),)
                    or rel.parts[:1] == ("avatars_classic",)
                ) and dfile.exists():
                    if dfile.stat().st_size == sfile.stat().st_size:
                        continue
                shutil.copy2(sfile, dfile)
        (dst / "bounce" / "clips").mkdir(parents=True, exist_ok=True)

    def _writable_town_root(self) -> Optional[Path]:
        cached = getattr(self, "_writable_root", None)
        if cached and (cached / "make_video.py").exists():
            return cached
        bundled = self._bundled_root()
        if not getattr(sys, "frozen", False) and bundled:
            clips = bundled / "bounce" / "clips"
            try:
                clips.mkdir(parents=True, exist_ok=True)
                probe = clips / ".write-probe"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink()
                self._writable_root = bundled
                return bundled
            except OSError:
                pass
        target = Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "town-engine"
        if bundled:
            bundled_ver = self._read_version_marker(bundled)
            target_ver = self._read_version_marker(target)
            if not (target / "make_video.py").exists():
                def _ignore(_dir: str, names: List[str]) -> List[str]:
                    return [n for n in names if n in ("__pycache__", ".venv", ".git")]
                shutil.copytree(bundled, target, ignore=_ignore, dirs_exist_ok=True)
                (target / "bounce" / "clips").mkdir(parents=True, exist_ok=True)
            elif bundled_ver and bundled_ver != target_ver:
                self._sync_engine_tree(bundled, target)
        if (target / "make_video.py").exists():
            self._writable_root = target
            return target
        return None

    def _blender_exe(self) -> str:
        appdata = Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "blender"
        try:
            if appdata.is_dir():
                hits = sorted(glob.glob(str(appdata / "**" / "blender.exe"), recursive=True), reverse=True)
                if hits:
                    return hits[0]
        except OSError:
            pass
        found = shutil.which("blender")
        if found:
            return found
        for base in (os.getenv("ProgramFiles", r"C:\Program Files"), os.getenv("LOCALAPPDATA", "")):
            if base:
                hits = sorted(glob.glob(os.path.join(base, "Blender Foundation", "Blender*", "blender.exe")), reverse=True)
                if hits:
                    return hits[0]
        winapps = os.path.join(os.getenv("ProgramFiles", r"C:\Program Files"), "WindowsApps", "BlenderFoundation.Blender*", "Blender", "blender.exe")
        hits = sorted(glob.glob(winapps), reverse=True)
        if hits:
            return hits[0]
        steam = r"C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe"
        return steam if os.path.isfile(steam) else ""

    def _ffmpeg_exe(self) -> str:
        appdata_bin = Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "bin" / "ffmpeg.exe"
        if appdata_bin.is_file():
            return str(appdata_bin)
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            for cand in (exe_dir / "bin" / "ffmpeg.exe", exe_dir.parent / "bin" / "ffmpeg.exe"):
                if cand.is_file():
                    return str(cand)
        found = shutil.which("ffmpeg")
        if found:
            return found
        try:
            import imageio_ffmpeg

            src = Path(imageio_ffmpeg.get_ffmpeg_exe())
            if src.is_file():
                appdata_bin.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, appdata_bin)
                return str(appdata_bin)
        except Exception:
            pass
        return ""

    def blender_install_status(self) -> Dict[str, Any]:
        with self._blender_lock:
            return dict(self._blender_job)

    def start_blender_install(self) -> Dict[str, Any]:
        if sys.platform != "win32":
            raise RuntimeError("La instalación automática de Blender es solo para Windows.")
        with self._blender_lock:
            if self._blender_job.get("running"):
                return dict(self._blender_job)
            self._blender_job = {
                "running": True,
                "status": "Buscando Blender 4.2 LTS…",
                "percent": 2,
                "error": None,
            }
        threading.Thread(target=self._install_blender_worker, daemon=True).start()
        return self.blender_install_status()

    def _set_blender_job(self, **changes: Any) -> None:
        with self._blender_lock:
            self._blender_job.update(changes)

    def _install_blender_worker(self) -> None:
        base_url = "https://download.blender.org/release/Blender4.2/"
        target_dir = Path(os.getenv("APPDATA") or Path.home()) / "TikTokLiveDesktop" / "blender"
        zip_path = target_dir / "_blender_download.zip"
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            req = urllib.request.Request(base_url, headers={"User-Agent": "TikTokLiveDesktop/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            matches = sorted(set(re.findall(r"blender-4\.2\.\d+-windows-x64\.zip", html)), reverse=True)
            if not matches:
                raise RuntimeError("No se encontró el paquete portable de Blender 4.2 LTS.")
            filename = matches[0]
            url = base_url + filename
            self._set_blender_job(status=f"Descargando {filename}…", percent=5)
            req = urllib.request.Request(url, headers={"User-Agent": "TikTokLiveDesktop/1.0"})
            with urllib.request.urlopen(req, timeout=1800) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                with open(zip_path, "wb") as out:
                    while True:
                        chunk = resp.read(1024 * 256)
                        if not chunk:
                            break
                        out.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            pct = 5 + int((downloaded / total) * 75)
                            self._set_blender_job(
                                status=f"Descargando {filename} ({downloaded // 1048576}/{total // 1048576} MB)…",
                                percent=min(80, pct),
                            )
            self._set_blender_job(status="Extrayendo Blender…", percent=82)
            with zipfile.ZipFile(zip_path, "r") as zf:
                members = zf.namelist()
                total_members = max(1, len(members))
                for idx, member in enumerate(members, 1):
                    dest = (target_dir / member).resolve()
                    if not str(dest).startswith(str(target_dir.resolve())):
                        continue
                    zf.extract(member, target_dir)
                    if idx % 200 == 0:
                        self._set_blender_job(percent=82 + int((idx / total_members) * 16))
            if zip_path.exists():
                zip_path.unlink()
            exe = self._blender_exe()
            if not exe:
                raise RuntimeError("Blender se extrajo pero no se encontró blender.exe.")
            self._set_blender_job(running=False, status="Blender listo", percent=100, error=None)
        except Exception as exc:
            if zip_path.exists():
                try:
                    zip_path.unlink()
                except OSError:
                    pass
            self._set_blender_job(running=False, status="Error", percent=0, error=str(exc))

    def _town_python(self) -> str:
        if getattr(sys, "frozen", False):
            return sys.executable
        for cand in self._town_candidates():
            venv_py = cand / ".venv" / "Scripts" / "python.exe"
            if venv_py.exists():
                return str(venv_py)
        return sys.executable

    def _voice_ready(self) -> bool:
        cached = getattr(self, "_voice_cached", None)
        if cached is not None:
            return cached
        root = self._town_root()
        if not root:
            self._voice_cached = False
            return False
        py = self._town_python()
        try:
            if getattr(sys, "frozen", False):
                import importlib.util

                ok = all(
                    importlib.util.find_spec(name) is not None
                    for name in ("edge_tts", "numpy", "scipy")
                )
            else:
                done = subprocess.run(
                    [py, "-c", "import edge_tts, numpy, scipy; print('ok')"],
                    capture_output=True, text=True, timeout=30,
                )
                ok = done.returncode == 0 and "ok" in done.stdout
        except Exception:
            ok = False
        self._voice_cached = ok
        return ok

    def town_status(self) -> Dict[str, Any]:
        root = self._town_root()
        blender = self._blender_exe()
        ffmpeg = self._ffmpeg_exe()
        return {
            "bundled": bool(root),
            "dir": str(root) if root else "",
            "blender": blender,
            "blender_install": self.blender_install_status(),
            "ffmpeg": ffmpeg,
            "python": self._town_python() if root else "",
            "voice_ready": self._voice_ready() if root else False,
            "ready": bool(root and blender and ffmpeg),
        }

    def _log(self, agent: str, text: str) -> None:
        with self._lock:
            self._state["log"] = (
                self._state["log"]
                + [{"agent": agent, "text": _text(text, 300), "at": time.time()}]
            )[-40:]

    def _progress(
        self,
        step: str,
        label: str,
        percent: int,
        *,
        phase: Optional[str] = None,
        tab: Optional[str] = None,
        detail: Optional[str] = None,
    ) -> None:
        with self._lock:
            patch: Dict[str, Any] = {
                "step": step,
                "label": label,
                "percent": max(0, min(100, percent)),
            }
            if phase is not None:
                patch["phase"] = phase
            if tab is not None:
                patch["tab"] = tab
            if detail is not None:
                patch["detail"] = detail
            elif label:
                patch["detail"] = label
            if self._state.get("started"):
                patch["elapsed_s"] = round(max(0.0, time.time() - float(self._state["started"])), 1)
            self._state.update(patch)

    def _update_stage(
        self,
        video_id: str,
        tab: str,
        *,
        status: Optional[str] = None,
        step: Optional[str] = None,
        detail: Optional[str] = None,
        percent: Optional[int] = None,
        started_at: Optional[float] = None,
        ended_at: Optional[float] = None,
        error: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            path = self.dir / f"{video_id}.json"
            if not path.exists():
                return
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return
        stages = data.get("stages") if isinstance(data.get("stages"), dict) else {}
        base = self._default_stages()
        for k, v in base.items():
            cur = stages.get(k) if isinstance(stages.get(k), dict) else {}
            stages[k] = {**v, **cur}
        st = stages[tab]
        now = time.time()
        if status is not None:
            st["status"] = status
        if step is not None:
            st["step"] = step
        if detail is not None:
            st["detail"] = detail
        if percent is not None:
            st["percent"] = max(0, min(100, int(percent)))
        if started_at is not None:
            st["started_at"] = float(started_at)
        elif st["status"] == "running" and not st.get("started_at"):
            st["started_at"] = now
        if ended_at is not None:
            st["ended_at"] = float(ended_at)
            if st.get("started_at"):
                st["elapsed_s"] = round(max(0.0, float(ended_at) - float(st["started_at"])), 1)
        elif st["status"] == "running" and st.get("started_at"):
            st["elapsed_s"] = round(max(0.0, now - float(st["started_at"])), 1)
        elif st["status"] in ("done", "error") and st.get("started_at"):
            st["ended_at"] = now
            st["elapsed_s"] = round(max(0.0, now - float(st["started_at"])), 1)
        if error is not None:
            st["error"] = error
        data["stages"] = stages
        if extra:
            data.update(extra)
        self._write(data)

    def _resolve_stages(self, data: Dict[str, Any], live_state: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        vid = data.get("id") or ""
        raw_stages = data.get("stages") if isinstance(data.get("stages"), dict) else {}
        stages = self._default_stages()
        now = time.time()
        is_active = bool(live_state.get("running") and live_state.get("video_id") == vid)

        for tab, default_stage in stages.items():
            cur = raw_stages.get(tab) if isinstance(raw_stages.get(tab), dict) else {}
            merged = {**default_stage, **cur}
            # Infer reasonable defaults for legacy projects saved without `stages`.
            if tab not in raw_stages:
                if tab == "idea" and (data.get("idea") or data.get("title")):
                    merged.update({"status": "done", "step": "guardado", "detail": "Configuración guardada", "percent": 100})
                elif tab == "guion" and (data.get("beats") or []):
                    n_beats = len(data.get("beats") or [])
                    merged.update({"status": "done", "step": "listo", "detail": f"{n_beats} beats · {data.get('words') or 0} palabras", "percent": 100})
                elif tab == "render" and self.video_file(vid):
                    q = (data.get("render") or {}).get("quality") or "preview"
                    merged.update({"status": "done", "step": "listo", "detail": f"Video {q} listo", "percent": 100})
            if merged["status"] == "running":
                if is_active and live_state.get("tab") == tab:
                    if live_state.get("step"):
                        merged["step"] = live_state["step"]
                    if live_state.get("detail") or live_state.get("label"):
                        merged["detail"] = live_state.get("detail") or live_state.get("label")
                    if live_state.get("percent"):
                        merged["percent"] = live_state["percent"]
                elif not is_active:
                    merged["status"] = "error" if merged.get("error") else "idle"
                    if not merged.get("detail"):
                        merged["detail"] = "Interrumpido"
                if merged.get("started_at") and merged["status"] == "running":
                    merged["elapsed_s"] = round(max(0.0, now - float(merged["started_at"])), 1)
            stages[tab] = merged

        if is_active and live_state.get("tab") in stages:
            atab = live_state["tab"]
            st = stages[atab]
            st["status"] = "running"
            if live_state.get("step"):
                st["step"] = live_state["step"]
            if live_state.get("detail") or live_state.get("label"):
                st["detail"] = live_state.get("detail") or live_state.get("label")
            st["percent"] = max(int(st.get("percent") or 0), int(live_state.get("percent") or 0))
            if not st.get("started_at"):
                st["started_at"] = float(live_state.get("started") or now)
            st["elapsed_s"] = round(max(0.0, now - float(st["started_at"])), 1)
        return stages

    # ----------------------------------------------------------------- models
    def base_url(self) -> str:
        settings = getattr(self.ai, "settings", None) or {}
        return str(settings.get("base_url") or "http://127.0.0.1:11434").rstrip("/")

    def installed_models(self) -> List[str]:
        names = set(groq_model_ids()) | set(gemini_model_ids())
        try:
            data = get_json(self.base_url() + "/api/tags", 4.0)
        except Exception:
            return sorted(names)
        names |= {
            _text(item.get("name") or item.get("model"), 120)
            for item in data.get("models") or []
            if isinstance(item, dict)
            and "embed" not in str(item.get("name") or item.get("model") or "").lower()
        }
        return sorted(name for name in names if name)

    def ai_provider(self) -> str:
        settings = getattr(self.ai, "settings", None) or {}
        return str(settings.get("provider") or "local").strip().lower()

    def default_model(self, installed: Optional[List[str]] = None) -> str:
        models = self.installed_models() if installed is None else installed
        # El proveedor de Ajustes manda: con Groq o Gemini se usa ese servicio
        # sin tener que elegir el modelo otra vez en esta pestaña.
        if self.ai_provider() != "local":
            return pick_provider_model(self.ai_provider(), "", models)
        for wanted in (
            "qwen2.5:14b", "qwen3.5:9b", "qwen2.5:7b", "gemma2:9b",
            "Qwen3:8b", "gemma4:e4b", "llama3.1:8b", "qwen2.5:3b", "llama3.2:3b",
        ):
            if wanted in models:
                return wanted
        if models:
            return models[0]
        settings = getattr(self.ai, "settings", None) or {}
        return str(settings.get("model") or "")

    def pick_model(self, wanted: Any, models: Optional[List[str]] = None) -> str:
        """Model for the provider in Ajustes; the tab value only wins if it matches."""
        names = self.installed_models() if models is None else models
        return pick_provider_model(
            self.ai_provider(), wanted, names, self.default_model(names)
        )

    # --------------------------------------------------------- custom templates
    def _custom_templates(self) -> List[Dict[str, str]]:
        if not self.templates_path.exists():
            return []
        try:
            raw = json.loads(self.templates_path.read_text(encoding="utf-8"))
        except Exception:
            return []
        out = []
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict):
                continue
            label = _text(item.get("label"), 80)
            brief = _text(item.get("brief"), 800)
            key = _text(item.get("id"), 60)
            if not label or not brief or not key:
                continue
            if any(item["id"] == key for item in TEMPLATES):
                continue
            out.append({"id": key, "label": label, "brief": brief, "custom": True})
        return out

    def templates(self) -> List[Dict[str, str]]:
        return list(TEMPLATES) + self._custom_templates()

    def _save_custom_templates(self, items: List[Dict[str, str]]) -> None:
        self.templates_path.parent.mkdir(parents=True, exist_ok=True)
        self.templates_path.write_text(
            json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def save_template(self, payload: Dict[str, Any]) -> Dict[str, str]:
        """Create or update a custom template. Built-in ones stay untouched."""
        label = _text(payload.get("label"), 80)
        brief = _text(payload.get("brief"), 800)
        if not label:
            raise ValueError("Falta el nombre de la plantilla.")
        if not brief:
            raise ValueError("Falta la consigna de la plantilla.")
        key = _slug(str(payload.get("id") or ""), 40) if payload.get("id") else _slug(label, 40)
        if any(item["id"] == key for item in TEMPLATES):
            key = _slug("mia-" + label, 40)
        items = self._custom_templates()
        item = {"id": key, "label": label, "brief": brief}
        replaced = False
        for index, existing in enumerate(items):
            if existing["id"] == key:
                items[index] = item
                replaced = True
                break
        if not replaced:
            items.append(item)
        self._save_custom_templates(items)
        return item

    def delete_template(self, key: str) -> bool:
        clean = _text(key, 60)
        if not clean or any(item["id"] == clean for item in TEMPLATES):
            return False
        items = self._custom_templates()
        kept = [item for item in items if item["id"] != clean]
        if len(kept) == len(items):
            return False
        self._save_custom_templates(kept)
        return True

    # ---------------------------------------------------- multi-agent Ollama
    @staticmethod
    def _mode(key: str) -> Dict[str, Any]:
        for item in MODES:
            if item["id"] == key:
                return item
        return MODES[0]

    def _template(self, key: str) -> Dict[str, str]:
        for item in self.templates():
            if item["id"] == key:
                return item
        return TEMPLATES[0]

    def _resolve_avatar(self, name: Any, valid_cast: List[str], fallback: str = "red") -> str:
        clean = _text(name, 40).lower()
        clean = CAST_ALIASES.get(clean, clean)
        if clean in valid_cast:
            return clean
        return fallback if fallback in valid_cast else (valid_cast[0] if valid_cast else "red")

    def _agent_architect(
        self,
        *,
        idea: str,
        template: Dict[str, str],
        mode: Dict[str, Any],
        seconds: int,
        elements: str,
        requested_cast: Dict[str, str],
        catalog: Dict[str, Any],
        model: str,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        started = time.time()
        valid_cast = self._valid_cast_ids(catalog)
        valid_sets = self._valid_set_ids(catalog)
        cast_summary = ", ".join(
            f"{c['engine_id']}" + (f" ({c['role']})" if c.get("role") else "")
            for c in (catalog.get("characters") or [])[:38]
        ) or ", ".join(valid_cast)
        sets_summary = "\n".join(
            f"- {s['engine_id']}: {s.get('use') or s.get('name')}"
            for s in (catalog.get("sets") or [])
        )
        props_sample = ", ".join(p["engine_id"] for p in (catalog.get("props") or [])[:45])
        creatures_sample = ", ".join(c["engine_id"] for c in (catalog.get("creatures") or []))

        locked_cast = {k: v for k, v in requested_cast.items() if v}
        beat_range = f"{mode['min_beats']} a {mode['max_beats']}"
        target_words = _words_for(seconds)

        system = (
            "Sos el Arquitecto Narrativo de videos verticales Roblox estilo «En este pueblo». "
            "Tu trabajo es diseñar una premisa viral sólida, un cast de hasta 4 personajes reales "
            "del motor y una escaleta beat por beat donde cada beat ocurre en un set real y se puede "
            "filmar con personajes Roblox. Devolvé únicamente JSON válido."
        )
        user = (
            f"Idea del autor: {idea}\n"
            f"Plantilla: {template['label']}. {template['brief']}\n"
            f"Modo: {mode['label']} ({seconds} s, ~{target_words} palabras totales, {beat_range} beats). {mode['brief']}\n"
            f"Elementos fijos pedidos: {elements or '(ninguno)'}\n"
            f"Cast fijado por el usuario: {json.dumps(locked_cast, ensure_ascii=False) if locked_cast else '(elegí del catálogo)'}\n\n"
            f"PERSONAJES DISPONIBLES (usá el ID exacto):\n{cast_summary}\n\n"
            f"SETS DISPONIBLES (usá la clave exacta):\n{sets_summary}\n\n"
            f"PROPS DISPONIBLES: {props_sample}\n"
            f"CRIATURAS DISPONIBLES: {creatures_sample}\n\n"
            "Requisitos de historia:\n"
            "1. Regla concreta + consecuencia caricaturesca fatal o permanente desde la frase 1.\n"
            "2. El protagonista ('yo') empieza en el lado perdedor de la regla.\n"
            "3. Incluí una segunda regla o trampa ('loophole') sembrada temprano que resuelve el clímax con acción.\n"
            + (
                "4. En modo historia completa: incluí un ser querido en peligro (~30-40%), un villano con rostro y escalada.\n"
                if mode["id"] == "full"
                else "4. En modo short: mantené el ritmo veloz con 1-2 ejemplos del pueblo y un giro claro.\n"
            )
            + "Devolvé SOLO JSON con esta forma exacta:\n"
            "{\n"
            '  "titulo": "2 a 4 palabras",\n'
            '  "pueblo": "nombre del pueblo",\n'
            '  "regla": "la regla y su consecuencia en 1 frase",\n'
            '  "loophole": "segunda regla que permite ganar al final",\n'
            '  "cast": {"yo": "red", "amigo": "mia", "querido": "mom", "villano": "mayor"},\n'
            '  "outline": [\n'
            '    {"fase": "gancho", "set": "school_front", "visual": "qué pasa en pantalla desde el frame 1"},\n'
            '    {"fase": "mundo", "set": "school_hall", "visual": "ejemplo concreto"}\n'
            "  ]\n"
            "}\n"
            f"El array 'outline' debe tener entre {mode['min_beats']} y {mode['max_beats']} pasos."
        )
        raw = chat_json(
            self.base_url(), model, system, user,
            max_tokens=2200, temperature=0.8, attempts=3,
        )
        raw_cast = raw.get("cast") if isinstance(raw.get("cast"), dict) else {}
        cast_map: Dict[str, str] = {}
        yo_av = self._resolve_avatar(locked_cast.get("protagonist") or raw_cast.get("yo") or raw_cast.get("protagonista"), valid_cast, "red")
        cast_map["yo"] = yo_av
        amigo_av = self._resolve_avatar(locked_cast.get("friend") or raw_cast.get("amigo"), valid_cast, "mia" if yo_av != "mia" else "jax")
        cast_map["amigo"] = amigo_av
        if locked_cast.get("loved_one") or raw_cast.get("querido") or mode["id"] == "full":
            fallback_love = "mom" if "mom" not in (yo_av, amigo_av) else "dad"
            cast_map["querido"] = self._resolve_avatar(locked_cast.get("loved_one") or raw_cast.get("querido"), valid_cast, fallback_love)
        if locked_cast.get("villain") or raw_cast.get("villano") or mode["id"] == "full":
            fallback_vil = "mayor" if "mayor" not in cast_map.values() else "principal"
            cast_map["villano"] = self._resolve_avatar(locked_cast.get("villain") or raw_cast.get("villano"), valid_cast, fallback_vil)

        outline_in = raw.get("outline") if isinstance(raw.get("outline"), list) else []
        outline: List[Dict[str, str]] = []
        for idx, item in enumerate(outline_in[: mode["max_beats"]]):
            if not isinstance(item, dict):
                continue
            s = str(item.get("set") or "").strip()
            if s not in valid_sets:
                s = set_for(item.get("visual"), item.get("fase"))
            outline.append({
                "fase": _text(item.get("fase") or ("gancho" if idx == 0 else "desarrollo"), 30),
                "set": s if s in valid_sets else "baseplate",
                "visual": _text(item.get("visual") or "", 180),
            })
        if len(outline) < 4:
            raise RuntimeError("El Arquitecto no generó una escaleta suficiente. Probá otro modelo.")

        arch = {
            "title": _text(raw.get("titulo") or raw.get("title"), 80) or "En este pueblo",
            "town": _text(raw.get("pueblo") or raw.get("town"), 80) or "Villa Niebla",
            "rule": _text(raw.get("regla"), 220),
            "loophole": _text(raw.get("loophole"), 220),
            "cast": cast_map,
            "outline": outline,
        }
        step = {
            "agent": "arquitecto",
            "model": model,
            "text": f"«{arch['title']}» · {len(outline)} beats · cast {', '.join(cast_map.values())}.",
            "ms": int((time.time() - started) * 1000),
        }
        return arch, step

    def _agent_writer(
        self,
        *,
        arch: Dict[str, Any],
        template: Dict[str, str],
        mode: Dict[str, Any],
        seconds: int,
        model: str,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        started = time.time()
        target_words = _words_for(seconds)
        outline_text = "\n".join(
            f"{i}. [{b['fase']} | set={b['set']}] {b['visual']}"
            for i, b in enumerate(arch["outline"])
        )
        roles_text = ", ".join(f"{role} (avatar {av})" for role, av in arch["cast"].items())
        system = (
            "Sos Guionista experto en Shorts virales estilo Roblox «En este pueblo». "
            "Escribís en español natural y directo, con frases cortas de 4 a 12 palabras, "
            "una sola imagen concreta por frase, sin moraleja ni despedidas. Devolvés únicamente JSON."
        )
        user = (
            f"Título: {arch['title']} | Pueblo: {arch['town']}\n"
            f"Plantilla: {template['label']}\n"
            f"Regla: {arch['rule']}\n"
            f"Loophole (clave final): {arch['loophole']}\n"
            f"Personajes (roles): {roles_text}\n"
            f"Meta de duración: {seconds} s -> aproximadamente {target_words} palabras en total.\n\n"
            f"ESCALETA:\n{outline_text}\n\n"
            "Reglas estrictas:\n"
            "- El beat 0 (gancho) DEBE empezar con «En este pueblo» o «En este mundo», tener <= 12 palabras "
            "y mostrar la regla + su consecuencia visible.\n"
            "- Cada beat tiene una frase de 4 a 12 palabras (máx 16) que se pueda actuar en Roblox.\n"
            "- En primera persona ('yo') funciona mejor; nombrá a los personajes por nombres simples acordes al cast.\n"
            "- Último beat: un callback concreto al inicio o remate seco. Sin moraleja ni 'seguime'.\n"
            "- Evaluá tu propio guion en 'score' (0-22) y devolvé JSON exacto:\n"
            "{\n"
            '  "score": 19,\n'
            '  "beats": [\n'
            '    {"index": 0, "set": "school_front", "text": "En este pueblo, si..."}\n'
            "  ]\n"
            "}"
        )
        beats: List[Dict[str, Any]] = []
        valid_sets = set(self._valid_set_ids())
        for attempt in range(2):
            raw = chat_json(
                self.base_url(), model, system,
                user if attempt == 0 else user + '\n\nIMPORTANTE: Devolvé JSON con la clave "beats" siendo una lista de al menos ' + str(len(arch["outline"])) + ' objetos {"index": 0, "set": "school_front", "text": "..."}.',
                max_tokens=3200, temperature=0.75 if attempt == 0 else 0.55, attempts=3,
            )
            beats_in = (
                raw.get("beats")
                or raw.get("frases")
                or raw.get("lineas")
                or raw.get("lines")
                or raw.get("escenas")
                or raw.get("script")
                or []
            )
            if isinstance(beats_in, str):
                beats_in = _lines(beats_in, len(arch["outline"]) + 4)
            beats = []
            if isinstance(beats_in, list):
                for i, item in enumerate(beats_in):
                    fallback_set = arch["outline"][min(i, len(arch["outline"]) - 1)]["set"]
                    if isinstance(item, str):
                        txt = _text(item, 220)
                        s = fallback_set
                    elif isinstance(item, dict):
                        txt = _text(item.get("text") or item.get("frase") or item.get("linea") or item.get("texto"), 220)
                        s = str(item.get("set") or fallback_set).strip()
                    else:
                        continue
                    if not txt:
                        continue
                    if s not in valid_sets:
                        s = fallback_set
                    beats.append({
                        "text": txt,
                        "set": s,
                        "phase": arch["outline"][min(i, len(arch["outline"]) - 1)]["fase"],
                        "visual": arch["outline"][min(i, len(arch["outline"]) - 1)]["visual"],
                    })
            if len(beats) >= 3:
                break

        if len(beats) < 3:
            raise RuntimeError("El Guionista no devolvió suficientes frases. Probá otro modelo.")

        words = sum(len(b["text"].split()) for b in beats)
        score = int(raw.get("score") or 17)
        step = {
            "agent": "guionista",
            "model": model,
            "text": f"{len(beats)} beats · {words}/{target_words} palabras · puntaje {score}/22.",
            "ms": int((time.time() - started) * 1000),
        }
        return beats, step

    def _sanitize_beat(
        self,
        beat_in: Dict[str, Any],
        idx: int,
        text: str,
        default_set: str,
        cast_roles: List[str],
        valid_sets: List[str],
    ) -> Dict[str, Any]:
        s = str(beat_in.get("set") or default_set).strip()
        if s not in valid_sets:
            s = default_set if default_set in valid_sets else "baseplate"

        primary = cast_roles[0] if cast_roles else "yo"
        secondary = cast_roles[1] if len(cast_roles) > 1 else primary

        # Sanitize place dict (keep actors well-spaced and facing camera).
        place_in = beat_in.get("place") if isinstance(beat_in.get("place"), dict) else {}
        place: Dict[str, List[float]] = {}
        default_slots = [(-2.5, 0.5, 0.0), (3.0, -0.5, -25.0), (-7.5, 1.0, 20.0), (7.5, 1.0, -25.0)]
        for r_idx, (role, coords) in enumerate(place_in.items()):
            if role not in cast_roles or not isinstance(coords, (list, tuple)) or len(coords) < 2:
                continue
            try:
                x = max(-18.0, min(18.0, float(coords[0])))
                y = max(-8.0, min(6.0, float(coords[1])))
                yaw = float(coords[2]) if len(coords) >= 3 else 0.0
                # Avoid back-of-head shots (-80..80 deg toward camera +y).
                while yaw > 180:
                    yaw -= 360
                while yaw < -180:
                    yaw += 360
                if abs(yaw) > 75:
                    yaw = 35.0 if yaw > 0 else -35.0
                place[role] = [round(x, 2), round(y, 2), round(yaw, 1)]
            except (TypeError, ValueError):
                continue

        if primary not in place:
            place[primary] = list(default_slots[0])

        # Enforce minimum 4.5 stud separation between placed actors.
        placed_keys = list(place.keys())
        for a_i in range(len(placed_keys)):
            for b_i in range(a_i + 1, len(placed_keys)):
                ka, kb = placed_keys[a_i], placed_keys[b_i]
                ax, ay, _ = place[ka]
                bx, by, byaw = place[kb]
                if math.hypot(bx - ax, by - ay) < 4.5:
                    shift = 5.0 if bx >= ax else -5.0
                    place[kb] = [round(max(-18.0, min(18.0, ax + shift)), 2), by, byaw]

        # Sanitize do actions
        do_in = beat_in.get("do") if isinstance(beat_in.get("do"), list) else []
        do: List[Dict[str, Any]] = []
        for act in do_in[:10]:
            if not isinstance(act, dict):
                continue
            who = str(act.get("who") or "").strip()
            verb = str(act.get("do") or "").strip()
            if who not in cast_roles or verb not in VALID_VERBS:
                continue
            if who not in place:
                slot = default_slots[min(len(place), len(default_slots) - 1)]
                place[who] = list(slot)
            clean: Dict[str, Any] = {"who": who, "do": verb}
            at = act.get("at", "w0")
            if isinstance(at, (int, float)):
                clean["at"] = round(max(0.0, float(at)), 2)
            elif isinstance(at, str) and re.fullmatch(r"w\d+([+-]\d+(\.\d+)?)?", at.strip()):
                clean["at"] = at.strip()
            else:
                clean["at"] = "w0"
            if verb == "face":
                face = FACE_ALIASES.get(str(act.get("face") or "worried").strip().lower(), str(act.get("face") or "worried").strip().lower())
                clean["face"] = face if face in VALID_FACES else "worried"
            elif verb == "pose":
                raw_pose = str(act.get("pose") or "hands_on_head").strip().lower()
                pose = POSE_ALIASES.get(raw_pose, raw_pose)
                clean["pose"] = pose if pose in VALID_POSES else "hands_on_head"
                if act.get("face"):
                    f = FACE_ALIASES.get(str(act["face"]).strip().lower(), str(act["face"]).strip().lower())
                    if f in VALID_FACES:
                        clean["face"] = f
            elif verb in ("hold", "eat", "give"):
                item = str(act.get("item") or "phone").strip()
                if item not in VALID_HAND_PROPS:
                    item = "phone"
                clean["item"] = item
                if verb == "give":
                    to = str(act.get("to") or secondary).strip()
                    clean["to"] = to if to in cast_roles else secondary
                if act.get("until"):
                    clean["until"] = act["until"]
            elif verb in ("walk", "run", "scurry", "carry", "ride", "rock_race"):
                to = act.get("to")
                if isinstance(to, (list, tuple)) and len(to) >= 2:
                    try:
                        clean["to"] = [round(max(-18.0, min(18.0, float(to[0]))), 2), round(max(-8.0, min(6.0, float(to[1]))), 2)]
                    except (TypeError, ValueError):
                        clean["to"] = [2.5, 0.5]
                else:
                    clean["to"] = [2.5, 0.5]
            elif verb == "point":
                xy = act.get("xy")
                if isinstance(xy, (list, tuple)) and len(xy) >= 2:
                    try:
                        clean["xy"] = [round(float(xy[0]), 2), round(float(xy[1]), 2)]
                    except (TypeError, ValueError):
                        clean["xy"] = [0.0, 0.5]
                else:
                    clean["xy"] = [0.0, 0.5]
            elif verb in ("hug", "high_five"):
                to = str(act.get("to") or secondary).strip()
                clean["to"] = to if to in cast_roles and to != who else secondary
                if clean["to"] not in place:
                    place[clean["to"]] = [place[who][0] + 5.0, place[who][1], 0.0]
            elif verb in ("help_up", "scoop"):
                tg = str(act.get("target") or act.get("to") or secondary).strip()
                clean["target"] = tg if tg in cast_roles and tg != who else secondary
                if clean["target"] not in place:
                    place[clean["target"]] = [place[who][0] + 5.0, place[who][1], 0.0]
            elif verb == "sit":
                on = str(act.get("on") or "floor").strip()
                valid_seats = VALID_SEATS_BY_SET.get(s, ())
                clean["on"] = on if on in valid_seats else "floor"
            elif verb in ("turkey", "unturkey"):
                clean["id"] = str(act.get("id") or "cr0").strip()
            elif verb == "fly":
                try:
                    clean["h"] = max(2.0, min(10.0, float(act.get("h") or 4.5)))
                except (TypeError, ValueError):
                    clean["h"] = 4.5
            elif verb == "sink":
                try:
                    clean["to"] = max(0.5, min(3.0, float(act.get("to") or 1.4)))
                except (TypeError, ValueError):
                    clean["to"] = 1.4
            elif verb == "bug":
                try:
                    clean["to"] = max(1, min(3, int(act.get("to") or 1)))
                except (TypeError, ValueError):
                    clean["to"] = 1
            elif verb == "fall":
                if act.get("face") in VALID_FACES:
                    clean["face"] = act["face"]
            do.append(clean)

        if not do:
            do = [{"who": primary, "do": "face", "face": "worried", "at": "w0"}]

        # Hook guarantee (Beat 0): must move >= 2.5 studs or sink >= 0.3 in first second.
        if idx == 0:
            has_big_motion = any(
                a["do"] in ("run", "fall", "drop", "sink", "scurry", "ride", "jump")
                and str(a.get("at", "w0")) in ("w0", "w1", "w2", "0", "0.0")
                for a in do
            )
            if not has_big_motion:
                place[primary] = [-3.5, -5.0, -35.0]
                do.insert(0, {"who": primary, "do": "run", "to": [1.0, 1.5], "at": "w0"})
                do.append({"who": primary, "do": "fall", "face": "shock", "at": "w3"})

        # Sanitize props (phone/camera are hand-only items built by _hand_item, not proplib.BUILDERS).
        props_in = beat_in.get("props") if isinstance(beat_in.get("props"), list) else []
        props: List[Dict[str, Any]] = []
        for p in props_in[:6]:
            if not isinstance(p, dict):
                continue
            pname = str(p.get("prop") or "").strip()
            if pname in ("phone", "camera"):
                if not any(d.get("do") == "hold" and d.get("item") == pname for d in do):
                    do.append({"who": primary, "do": "hold", "item": pname, "at": "w0"})
                continue
            if pname not in VALID_PLACE_PROPS and pname not in VALID_HAND_PROPS:
                continue
            entry: Dict[str, Any] = {"prop": pname, "name": str(p.get("name") or pname)}
            pos = p.get("pos")
            if isinstance(pos, (list, tuple)) and len(pos) >= 2:
                try:
                    entry["pos"] = [
                        round(max(-16.0, min(16.0, float(pos[0]))), 2),
                        round(max(-10.0, min(6.0, float(pos[1]))), 2),
                        round(float(pos[2]) if len(pos) >= 3 else 0.0, 2),
                    ]
                except (TypeError, ValueError):
                    entry["pos"] = [0.0, -2.5, 0.0]
            else:
                entry["pos"] = [0.0, -2.5, 0.0]
            props.append(entry)

        # Sanitize creatures (turkeys)
        turkeys_in = beat_in.get("turkeys") if isinstance(beat_in.get("turkeys"), list) else []
        turkeys: List[Dict[str, Any]] = []
        for t_idx, tk in enumerate(turkeys_in[:4]):
            if not isinstance(tk, dict):
                continue
            style = str(tk.get("style") or "turkey").split(":", 1)[0].strip()
            if style not in VALID_CREATURES:
                continue
            at_val = tk.get("at")
            if not (isinstance(at_val, list) and len(at_val) >= 2) and at_val not in place:
                at_val = [2.5 + t_idx * 2.5, -1.5, 0.0]
            t_clean: Dict[str, Any] = {
                "id": str(tk.get("id") or f"cr{t_idx}"),
                "style": str(tk.get("style") or style),
                "at": at_val,
            }
            if tk.get("scale"):
                try:
                    t_clean["scale"] = max(0.25, min(4.0, float(tk["scale"])))
                except (TypeError, ValueError):
                    pass
            turkeys.append(t_clean)
        # Ensure any turkey/unturkey verb references an existing creature id.
        existing_tk_ids = {t["id"] for t in turkeys}
        for act in do:
            if act.get("do") in ("turkey", "unturkey") and act.get("id") not in existing_tk_ids:
                tid = act["id"]
                turkeys.append({"id": tid, "style": "turkey", "at": act["who"]})
                existing_tk_ids.add(tid)

        # Sanitize sfx
        sfx_in = beat_in.get("sfx") if isinstance(beat_in.get("sfx"), list) else []
        sfx: List[List[Any]] = []
        for item in sfx_in[:3]:
            if isinstance(item, (list, tuple)) and len(item) >= 2 and str(item[0]) in VALID_SFX:
                sfx.append([str(item[0]), str(item[1]), 0.55])
        if idx == 0 and not sfx:
            sfx.append(["sparkle", "w0", 0.6])

        # Sanitize life [walkers, groups]
        life_raw = beat_in.get("life")
        life = [2, 1]
        if isinstance(life_raw, (list, tuple)) and len(life_raw) >= 2:
            try:
                life = [max(0, min(6, int(life_raw[0]))), max(0, min(4, int(life_raw[1])))]
            except (TypeError, ValueError):
                pass
        if "bedroom" in s or "night" in s:
            life = [0, 0]

        out: Dict[str, Any] = {
            "text": text,
            "set": s,
            "place": place,
            "do": do,
            "life": life,
        }
        if props:
            out["props"] = props
        if turkeys:
            out["turkeys"] = turkeys
        if sfx:
            out["sfx"] = sfx
        if beat_in.get("bus") is not None and s == "school_front":
            out["bus"] = "w2"
        if beat_in.get("followers") and isinstance(beat_in["followers"], list):
            flist = []
            for f in beat_in["followers"][:1]:
                if isinstance(f, dict) and f.get("leader") in cast_roles:
                    flist.append({
                        "leader": f["leader"],
                        "n": max(4, min(20, int(f.get("n") or 10))),
                        "cols": 4,
                        "gap": 2.4,
                        "back": 2.8,
                        "row": 2.4,
                        "gait": "run" if f.get("gait") == "run" else "walk",
                    })
            if flist:
                out["followers"] = flist
        return out

    def _agent_director(
        self,
        *,
        arch: Dict[str, Any],
        script_beats: List[Dict[str, Any]],
        catalog: Dict[str, Any],
        model: str,
        on_batch: Optional[Any] = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        started = time.time()
        cast_roles = list(arch["cast"].keys())
        valid_sets = self._valid_set_ids(catalog)
        hand_list = ", ".join(sorted(VALID_HAND_PROPS))
        place_list = ", ".join(sorted(VALID_PLACE_PROPS))
        creatures_list = ", ".join(sorted(VALID_CREATURES))
        verbs_list = "run, walk, fall, fall_back, drop, sink, pop, jump, hop, pose, look, nod, shock, wave, point, face, hold, sit, stand, sleep, eat, ride, give, hug, high_five, bug, cure, fly, land, turkey, unturkey"
        faces_list = ", ".join(sorted(VALID_FACES))

        staged: List[Dict[str, Any]] = []
        prev_context = "(inicio del video)"

        system = (
            "Sos Director de Escena 3D del motor Town (Blender/Roblox). "
            "Convertís frases en beats de plan.json con sets, posiciones [x, y, yaw], "
            "verbos en palabras ('w0', 'w3'...), props y caras expresivas. "
            "REGLA CRÍTICA: cada objeto o lugar mencionado en la frase DEBE estar en 'set', 'props', 'do' (hold/verbo) o 'turkeys'. "
            "Los personajes miran hacia cámara (+y), es decir yaw entre -60 y 60 (0 = frente). "
            "Devolvé únicamente JSON válido."
        )

        total_beats = len(script_beats)
        total_batches = max(1, (total_beats + DIRECTOR_BATCH_SIZE - 1) // DIRECTOR_BATCH_SIZE)
        for batch_idx, start in enumerate(range(0, total_beats, DIRECTOR_BATCH_SIZE)):
            chunk = script_beats[start : start + DIRECTOR_BATCH_SIZE]
            if on_batch:
                try:
                    on_batch(batch_idx, total_batches, start, start + len(chunk), total_beats)
                except Exception:
                    pass
            chunk_lines = "\n".join(
                f"{start + offset}. [set_sugerido={b['set']}] \"{b['text']}\" (visual: {b['visual']})"
                for offset, b in enumerate(chunk)
            )
            user = (
                f"Roles del cast: {json.dumps(arch['cast'], ensure_ascii=False)}\n"
                f"Estado anterior: {prev_context}\n\n"
                f"Sets válidos: {', '.join(valid_sets)}\n"
                f"Props en mano (hold item): {hand_list}\n"
                f"Props colocables (props): {place_list}\n"
                f"Criaturas (turkeys style): {creatures_list}\n"
                f"Verbos: {verbs_list}\n"
                f"Caras: {faces_list}\n\n"
                f"BEATS A DIRIGIR ({start}..{start + len(chunk) - 1}):\n{chunk_lines}\n\n"
                "Devolvé JSON con la clave 'beats' (uno por cada beat pedido, en el mismo orden):\n"
                "{\n"
                '  "beats": [\n'
                "    {\n"
                '      "index": 0,\n'
                '      "set": "school_front",\n'
                '      "place": {"yo": [-6, 0.5, -55], "amigo": [4, -0.5, 35]},\n'
                '      "do": [\n'
                '        {"who": "yo", "do": "run", "to": [0.5, 0.5], "at": "w0"},\n'
                '        {"who": "yo", "do": "hold", "item": "phone", "at": "w0"},\n'
                '        {"who": "yo", "do": "fall", "face": "shock", "at": "w4"}\n'
                "      ],\n"
                '      "props": [{"prop": "statue_broken", "name": "statue_broken", "pos": [0, -2, 0]}],\n'
                '      "sfx": [["sparkle", "w0", 0.6]],\n'
                '      "life": [3, 1]\n'
                "    }\n"
                "  ]\n"
                "}"
            )
            raw = chat_json(
                self.base_url(), model, system, user,
                max_tokens=2800, temperature=0.25, attempts=3,
            )
            raw_beats = raw.get("beats") if isinstance(raw.get("beats"), list) else []
            for offset, src_beat in enumerate(chunk):
                idx = start + offset
                candidate = raw_beats[offset] if offset < len(raw_beats) and isinstance(raw_beats[offset], dict) else {}
                clean = self._sanitize_beat(
                    candidate, idx, src_beat["text"], src_beat["set"], cast_roles, valid_sets
                )
                staged.append(clean)
            last = staged[-1]
            prev_context = f"último set={last['set']}, place={json.dumps(last['place'])}"

        step = {
            "agent": "director",
            "model": model,
            "text": f"{len(staged)} beats dirigidos con props, poses y cámaras automáticas.",
            "ms": int((time.time() - started) * 1000),
        }
        return staged, step

    def _beats_to_acts(self, beats: List[Dict[str, Any]]) -> Tuple[str, List[str], str]:
        if not beats:
            return "", [], ""
        if len(beats) == 1:
            return beats[0]["text"], [], ""
        if len(beats) == 2:
            return beats[0]["text"], [beats[1]["text"]], ""
        return beats[0]["text"], [b["text"] for b in beats[1:-1]], beats[-1]["text"]

    # ------------------------------------------------------------ plan & save
    def _validate_plan_inputs(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        idea = _text(payload.get("idea"), 1200)
        if not idea:
            raise ValueError("Escribí la idea del video.")
        template = self._template(str(payload.get("template") or "").strip())
        mode = self._mode(str(payload.get("mode") or "short").strip())
        seconds = _seconds(payload.get("seconds"), mode["id"])
        elements = _text(payload.get("elements"), 600)

        models = self.installed_models()
        creative_model = self.pick_model(payload.get("model"), models)
        director_model = self.pick_model(payload.get("director_model"), models) or creative_model
        if not creative_model:
            raise RuntimeError("Elegí un modelo de Ollama o agregá una key de Groq o Gemini.")

        requested_cast = {
            "protagonist": _text(payload.get("protagonist"), 40).lower(),
            "friend": _text(payload.get("friend"), 40).lower(),
            "loved_one": _text(payload.get("loved_one"), 40).lower(),
            "villain": _text(payload.get("villain"), 40).lower(),
        }
        return {
            "idea": idea,
            "template": template,
            "mode": mode,
            "seconds": seconds,
            "elements": elements,
            "creative_model": creative_model,
            "director_model": director_model,
            "requested_cast": requested_cast,
            "voice": _text(payload.get("voice"), 60) or SPANISH_VOICES[0]["id"],
            "music_asset_id": _text(payload.get("music_asset_id"), 40),
        }

    def start_plan(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Save the initial prompt+config state immediately and launch AI generation in background."""
        cfg = self._validate_plan_inputs(payload)
        req_id = _text(payload.get("id"), 120)
        now = time.time()
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Ya hay otro proceso en ejecución. Podés abrirlo desde Proyectos.")

        existing: Dict[str, Any] = {}
        if req_id and re.fullmatch(r"[A-Za-z0-9._-]{1,120}", req_id) and (self.dir / f"{req_id}.json").exists():
            try:
                existing = self.load(req_id)
            except Exception:
                existing = {}

        title_hint = cfg["idea"].split("\n")[0][:60].strip() or "En este pueblo"
        vid = existing.get("id") or self._new_id(title_hint)
        stages = self._default_stages()
        stages["idea"].update({
            "status": "running",
            "step": "arquitecto",
            "detail": f"Arquitecto ({cfg['creative_model']}): diseñando regla, trampa y cast…",
            "percent": 15,
            "started_at": now,
            "ended_at": 0.0,
            "elapsed_s": 0.0,
            "error": "",
        })
        stages["guion"].update({
            "status": "idle",
            "step": "en_cola",
            "detail": "Esperando al Arquitecto…",
            "percent": 0,
        })
        if existing.get("stages", {}).get("render"):
            stages["render"] = existing["stages"]["render"]

        initial: Dict[str, Any] = {
            "id": vid,
            "version": 2,
            "title": existing.get("title") or title_hint,
            "town": existing.get("town") or "",
            "rule": existing.get("rule") or "",
            "loophole": existing.get("loophole") or "",
            "idea": cfg["idea"],
            "elements": cfg["elements"],
            "mode": cfg["mode"]["id"],
            "mode_label": cfg["mode"]["label"],
            "template": cfg["template"]["id"],
            "template_label": cfg["template"]["label"],
            "seconds": cfg["seconds"],
            "target_words": _words_for(cfg["seconds"]),
            "words": len(existing.get("script", "").split()) if existing.get("script") else 0,
            "protagonist": cfg["requested_cast"]["protagonist"] or existing.get("protagonist") or "",
            "friend": cfg["requested_cast"]["friend"] or existing.get("friend") or "",
            "loved_one": cfg["requested_cast"]["loved_one"] or existing.get("loved_one") or "",
            "villain": cfg["requested_cast"]["villain"] or existing.get("villain") or "",
            "cast_map": existing.get("cast_map") or {},
            "place": existing.get("place") or "",
            "hook": existing.get("hook") or "",
            "development": existing.get("development") or [],
            "twist": existing.get("twist") or "",
            "beats": existing.get("beats") or [],
            "script": existing.get("script") or "",
            "model": cfg["creative_model"],
            "director_model": cfg["director_model"],
            "music_asset_id": cfg["music_asset_id"],
            "voice": cfg["voice"],
            "steps": existing.get("steps") or [],
            "check": existing.get("check"),
            "render": existing.get("render") or {"state": "idle", "quality": "", "progress": 0, "label": ""},
            "stages": stages,
            "created_at": existing.get("created_at") or datetime.now().isoformat(timespec="seconds"),
        }
        self._write(initial)

        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Ya hay otro proceso en ejecución.")
            self._state = {
                **self._empty_state(),
                "running": True,
                "phase": "plan",
                "tab": "idea",
                "step": "arquitecto",
                "label": f"Arquitecto ({cfg['creative_model']})…",
                "detail": stages["idea"]["detail"],
                "percent": 15,
                "started": now,
                "elapsed_s": 0.0,
                "video_id": vid,
                "log": [],
            }
        threading.Thread(target=self._plan_run, args=(vid, cfg), daemon=True).start()
        return {"ok": True, "video": self.load(vid), "status": self.status()}

    def _plan_run(self, video_id: str, cfg: Dict[str, Any]) -> None:
        idea_t0 = time.time()
        active_tab = "idea"
        try:
            cat = self._catalog()
            self._progress(
                "arquitecto",
                f"Arquitecto ({cfg['creative_model']})…",
                20,
                phase="plan",
                tab="idea",
                detail=f"Arquitecto ({cfg['creative_model']}): diseñando pueblo, regla, trampa y cast…",
            )
            self._log("arquitecto", f"Creando premisa con {cfg['creative_model']}…")
            arch, step1 = self._agent_architect(
                idea=cfg["idea"],
                template=cfg["template"],
                mode=cfg["mode"],
                seconds=cfg["seconds"],
                elements=cfg["elements"],
                requested_cast=cfg["requested_cast"],
                catalog=cat,
                model=cfg["creative_model"],
            )
            idea_t1 = time.time()
            self._update_stage(
                video_id,
                "idea",
                status="done",
                step="arquitecto_listo",
                detail=f"Premisa y cast listos en {idea_t1 - idea_t0:.1f}s ({arch['title']})",
                percent=100,
                started_at=idea_t0,
                ended_at=idea_t1,
                extra={
                    "title": arch["title"],
                    "town": arch["town"],
                    "rule": arch["rule"],
                    "loophole": arch["loophole"],
                    "cast_map": arch["cast"],
                    "protagonist": arch["cast"].get("yo", "red"),
                    "steps": [step1],
                },
            )

            active_tab = "guion"
            guion_t0 = time.time()
            writer_detail = f"Guionista ({cfg['creative_model']}): escribiendo beats en español (~{cfg['seconds']}s)…"
            self._progress("guionista", "Guionista redactando…", 15, phase="plan", tab="guion", detail=writer_detail)
            self._update_stage(
                video_id,
                "guion",
                status="running",
                step="guionista",
                detail=writer_detail,
                percent=15,
                started_at=guion_t0,
            )
            self._log("guionista", f"Escribiendo guion (~{_words_for(cfg['seconds'])} palabras)…")
            script_beats, step2 = self._agent_writer(
                arch=arch, template=cfg["template"], mode=cfg["mode"], seconds=cfg["seconds"], model=cfg["creative_model"],
            )
            hook0, dev0, twist0 = self._beats_to_acts(script_beats)
            self._update_stage(
                video_id,
                "guion",
                status="running",
                step="director",
                detail=f"Guionista listo ({len(script_beats)} beats). Iniciando Director 3D…",
                percent=35,
                extra={
                    "hook": hook0,
                    "development": dev0,
                    "twist": twist0,
                    "steps": [step1, step2],
                },
            )

            def _on_director_batch(b_idx: int, b_total: int, b_start: int, b_end: int, b_count: int) -> None:
                pct = 35 + int(60 * b_idx / max(1, b_total))
                msg = f"Director ({cfg['director_model']}): lote {b_idx + 1}/{b_total} (beats {b_start + 1}-{b_end} de {b_count})…"
                self._progress("director", f"Director lote {b_idx + 1}/{b_total}", pct, phase="plan", tab="guion", detail=msg)
                self._update_stage(video_id, "guion", status="running", step="director", detail=msg, percent=pct)

            self._log("director", f"Dirigiendo {len(script_beats)} beats con {cfg['director_model']}…")
            staged_beats, step3 = self._agent_director(
                arch=arch,
                script_beats=script_beats,
                catalog=cat,
                model=cfg["director_model"],
                on_batch=_on_director_batch,
            )

            hook, dev, twist = self._beats_to_acts(staged_beats)
            script = " ".join(b["text"].strip() for b in staged_beats if b["text"].strip())
            guion_t1 = time.time()
            n_words = len(script.split())
            self._update_stage(
                video_id,
                "guion",
                status="done",
                step="listo",
                detail=f"{len(staged_beats)} beats · {n_words} palabras · {guion_t1 - guion_t0:.1f}s",
                percent=100,
                started_at=guion_t0,
                ended_at=guion_t1,
                extra={
                    "place": staged_beats[0]["set"] if staged_beats else "baseplate",
                    "hook": hook,
                    "development": dev,
                    "twist": twist,
                    "beats": staged_beats,
                    "script": script,
                    "words": n_words,
                    "steps": [step1, step2, step3],
                },
            )
            self._log("director", f"Guion listo: {len(staged_beats)} beats.")
            with self._lock:
                self._state.update({
                    "running": False,
                    "phase": "plan",
                    "tab": "guion",
                    "step": "listo",
                    "label": "Guion y staging listos",
                    "detail": f"{len(staged_beats)} beats · {n_words} palabras",
                    "percent": 100,
                    "elapsed_s": round(max(0.0, guion_t1 - float(self._state.get("started") or guion_t0)), 1),
                    "video_id": video_id,
                })
        except Exception as exc:
            err = str(exc)
            self._update_stage(
                video_id,
                active_tab,
                status="error",
                step="error",
                detail=f"Error: {err[:180]}",
                percent=0,
                ended_at=time.time(),
                error=err,
            )
            with self._lock:
                self._state.update({
                    "running": False,
                    "step": "error",
                    "tab": active_tab,
                    "label": "Error generando guion",
                    "detail": err[:180],
                    "error": err,
                    "video_id": video_id,
                })
            self._log("error", err)

    def plan(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self._validate_plan_inputs(payload)
        cat = self._catalog()
        arch, step1 = self._agent_architect(
            idea=cfg["idea"], template=cfg["template"], mode=cfg["mode"], seconds=cfg["seconds"],
            elements=cfg["elements"], requested_cast=cfg["requested_cast"],
            catalog=cat, model=cfg["creative_model"],
        )
        script_beats, step2 = self._agent_writer(
            arch=arch, template=cfg["template"], mode=cfg["mode"], seconds=cfg["seconds"], model=cfg["creative_model"],
        )
        staged_beats, step3 = self._agent_director(
            arch=arch, script_beats=script_beats, catalog=cat, model=cfg["director_model"],
        )

        hook, dev, twist = self._beats_to_acts(staged_beats)
        script = " ".join(b["text"].strip() for b in staged_beats if b["text"].strip())
        return {
            "ok": True,
            "version": 2,
            "title": arch["title"],
            "town": arch["town"],
            "rule": arch["rule"],
            "loophole": arch["loophole"],
            "mode": cfg["mode"]["id"],
            "mode_label": cfg["mode"]["label"],
            "template": cfg["template"]["id"],
            "template_label": cfg["template"]["label"],
            "cast_map": arch["cast"],
            "protagonist": arch["cast"].get("yo", "red"),
            "place": staged_beats[0]["set"] if staged_beats else "baseplate",
            "hook": hook,
            "development": dev,
            "twist": twist,
            "beats": staged_beats,
            "script": script,
            "seconds": cfg["seconds"],
            "words": len(script.split()),
            "target_words": _words_for(cfg["seconds"]),
            "model": cfg["creative_model"],
            "director_model": cfg["director_model"],
            "music_asset_id": cfg["music_asset_id"],
            "voice": cfg["voice"],
            "steps": [step1, step2, step3],
            "idea": cfg["idea"],
            "elements": cfg["elements"],
        }

    def _compose_from_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        template = self._template(str(payload.get("template") or "").strip())
        mode = self._mode(str(payload.get("mode") or "short").strip())
        seconds = _seconds(payload.get("seconds"), mode["id"])
        valid_cast = self._valid_cast_ids()
        valid_sets = self._valid_set_ids()

        cast_map = payload.get("cast_map") if isinstance(payload.get("cast_map"), dict) else {}
        if not cast_map:
            prot = self._resolve_avatar(payload.get("protagonist") or "red", valid_cast, "red")
            friend = self._resolve_avatar(payload.get("friend") or ("mia" if prot != "mia" else "jax"), valid_cast, "mia")
            cast_map = {"yo": prot, "amigo": friend}
        else:
            cast_map = {
                str(role): self._resolve_avatar(av, valid_cast, "red")
                for role, av in cast_map.items()
            }

        raw_beats = payload.get("beats") if isinstance(payload.get("beats"), list) else []
        hook = _text(payload.get("hook"), 240)
        twist = _text(payload.get("twist"), 240)
        dev = _lines(payload.get("development"), 40)

        beats: List[Dict[str, Any]] = []
        if raw_beats:
            for idx, b in enumerate(raw_beats):
                if not isinstance(b, dict):
                    continue
                txt = _text(b.get("text"), 240)
                if not txt:
                    continue
                beats.append(self._sanitize_beat(
                    b, idx, txt, str(b.get("set") or set_for(txt)), list(cast_map.keys()), valid_sets
                ))
        elif hook and twist and dev:
            lines = [hook] + dev + [twist]
            place_override = _text(payload.get("place"), 40)
            for idx, line in enumerate(lines):
                default_set = place_override if place_override in valid_sets else set_for(line)
                beats.append(self._sanitize_beat({}, idx, line, default_set, list(cast_map.keys()), valid_sets))

        if not beats:
            raise ValueError("Faltan las frases o beats del guion.")

        hook_txt, dev_list, twist_txt = self._beats_to_acts(beats)
        script = " ".join(b["text"].strip() for b in beats if b["text"].strip())
        return {
            "version": 2,
            "title": _text(payload.get("title"), 80) or "En este pueblo",
            "town": _text(payload.get("town"), 80),
            "rule": _text(payload.get("rule"), 240),
            "loophole": _text(payload.get("loophole"), 240),
            "mode": mode["id"],
            "mode_label": mode["label"],
            "template": template["id"],
            "template_label": template["label"],
            "cast_map": cast_map,
            "protagonist": cast_map.get("yo", "red"),
            "place": beats[0]["set"],
            "hook": hook_txt,
            "development": dev_list,
            "twist": twist_txt,
            "script": script,
            "beats": beats,
            "seconds": seconds,
            "words": len(script.split()),
            "target_words": _words_for(seconds),
            "model": _text(payload.get("model"), 120),
            "director_model": _text(payload.get("director_model"), 120),
            "music_asset_id": _text(payload.get("music_asset_id"), 40),
            "voice": _text(payload.get("voice"), 60) or SPANISH_VOICES[0]["id"],
            "idea": _text(payload.get("idea"), 1200),
            "elements": _text(payload.get("elements"), 600),
            "friend": _text(payload.get("friend"), 40).lower(),
            "loved_one": _text(payload.get("loved_one"), 40).lower(),
            "villain": _text(payload.get("villain"), 40).lower(),
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }

    def create(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        video_id = _text(payload.get("id"), 120)
        has_content = bool(
            (isinstance(payload.get("beats"), list) and payload["beats"])
            or (payload.get("hook") and payload.get("twist") and payload.get("development"))
        )
        if has_content:
            video = self._compose_from_payload(payload)
            if video_id and re.fullmatch(r"[A-Za-z0-9._-]{1,120}", video_id) and (self.dir / f"{video_id}.json").exists():
                existing = json.loads((self.dir / f"{video_id}.json").read_text(encoding="utf-8"))
                video["id"] = video_id
                video["created_at"] = existing.get("created_at") or video["created_at"]
                for keep in ("idea", "elements", "friend", "loved_one", "villain", "steps", "check", "render"):
                    if not video.get(keep) and existing.get(keep):
                        video[keep] = existing[keep]
                stages = existing.get("stages") if isinstance(existing.get("stages"), dict) else self._default_stages()
            else:
                video["id"] = self._new_id(video["title"])
                stages = self._default_stages()
            stages["idea"] = {
                **stages.get("idea", {}),
                "status": "done",
                "step": "guardado",
                "detail": "Configuración guardada",
                "percent": 100,
            }
            stages["guion"] = {
                **stages.get("guion", {}),
                "status": "done",
                "step": "listo",
                "detail": f"{len(video['beats'])} beats · {video['words']} palabras",
                "percent": 100,
            }
            video["stages"] = stages
            self._write(video)
            return {"ok": True, "video": self.load(video["id"])}

        idea = _text(payload.get("idea"), 1200)
        if not idea:
            raise ValueError("Escribí la idea o completá el guion primero.")
        request = dict(payload)
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Ya hay un proceso en curso. Esperá a que termine.")
            self._state = {**self._empty_state(), "running": True, "started": time.time()}
        threading.Thread(target=self._run_full_background, args=(request,), daemon=True).start()
        return {"ok": True, **self.status()}

    def _run_full_background(self, request: Dict[str, Any]) -> None:
        try:
            self._progress("guionista", "Arquitecto y guionista escribiendo…", 15)
            planned = self.plan(request)
            planned["id"] = self._new_id(planned["title"])
            self._write(planned)
            self._start_render(
                planned["id"],
                quality=str(request.get("quality") or "preview"),
                wait_state=False,
            )
            with self._lock:
                self._state.update({
                    "running": False, "step": "listo", "label": "Video listo",
                    "percent": 100, "video_id": planned["id"],
                })
        except Exception as exc:
            with self._lock:
                self._state.update({"running": False, "step": "error", "label": "Error", "error": str(exc)})
            self._log("error", str(exc))

    def _new_id(self, title: str) -> str:
        base = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{_slug(title)}"
        candidate = base
        index = 2
        while (self.dir / f"{candidate}.json").exists():
            candidate = f"{base}-{index}"
            index += 1
        return candidate

    def _write(self, video: Dict[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / f"{video['id']}.json"
        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(video, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    # ------------------------------------------------------------------- list
    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            live_state = {**self._state, "log": list(self._state["log"])}
        now = time.time()
        items: List[Dict[str, Any]] = []
        for path in sorted(self.dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            vid = data.get("id") or path.stem
            data["id"] = vid
            render = data.get("render") if isinstance(data.get("render"), dict) else {}
            stages = self._resolve_stages(data, live_state)
            sheets = self.sheets(vid)
            has_video = bool(self.video_file(vid)) and render.get("state") != "rendering"
            is_running = bool(live_state.get("running") and live_state.get("video_id") == vid)
            active_tab = live_state.get("tab") if is_running else ""
            job: Optional[Dict[str, Any]] = None
            if is_running:
                started = float(live_state.get("started") or now)
                job = {
                    "running": True,
                    "phase": live_state.get("phase") or "",
                    "tab": active_tab,
                    "step": live_state.get("step") or "",
                    "detail": live_state.get("detail") or live_state.get("label") or "Trabajando…",
                    "percent": int(live_state.get("percent") or 0),
                    "started_at": started,
                    "elapsed_s": round(max(0.0, now - started), 1),
                }
            items.append(
                {
                    "id": vid,
                    "title": data.get("title") or path.stem,
                    "idea": _text(data.get("idea"), 140),
                    "template_label": data.get("template_label") or "",
                    "mode": data.get("mode") or "short",
                    "mode_label": data.get("mode_label") or "",
                    "seconds": data.get("seconds") or 0,
                    "words": data.get("words") or 0,
                    "beats": len(data.get("beats") or []),
                    "created_at": data.get("created_at") or "",
                    "quality": render.get("quality") or "",
                    "render_state": render.get("state") or "idle",
                    "has_video": has_video,
                    "sheets_count": len(sheets),
                    "thumb_url": f"/api/roblox/{vid}/sheet/{sheets[0]}" if sheets else "",
                    "stages": stages,
                    "job": job,
                }
            )
        return sorted(items, key=lambda item: item.get("created_at") or "", reverse=True)

    def load(self, video_id: str) -> Dict[str, Any]:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", video_id or ""):
            raise FileNotFoundError(video_id)
        path = self.dir / f"{video_id}.json"
        if not path.exists():
            raise FileNotFoundError(video_id)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["id"] = data.get("id") or video_id
        with self._lock:
            live_state = {**self._state, "log": list(self._state["log"])}
        now = time.time()
        render = data.get("render") if isinstance(data.get("render"), dict) else {}
        video_path = self.video_file(video_id)
        is_running = bool(live_state.get("running") and live_state.get("video_id") == video_id)
        if render.get("state") == "rendering" and is_running:
            data["has_video"] = False
            data["video_url"] = ""
        else:
            data["has_video"] = bool(video_path)
            data["video_url"] = f"/api/roblox/{video_id}/video" if video_path else ""
            if video_path and render.get("state") not in ("error",):
                render = {**render, "state": "ready"}
            elif not is_running and render.get("state") == "rendering":
                render = {**render, "state": "idle", "label": ""}
        data["render"] = render
        data["sheets"] = self.sheets(video_id)
        data["stages"] = self._resolve_stages(data, live_state)
        if is_running:
            started = float(live_state.get("started") or now)
            data["active_job"] = {
                "running": True,
                "phase": live_state.get("phase") or "",
                "tab": live_state.get("tab") or "",
                "step": live_state.get("step") or "",
                "detail": live_state.get("detail") or live_state.get("label") or "",
                "percent": int(live_state.get("percent") or 0),
                "started_at": started,
                "elapsed_s": round(max(0.0, now - started), 1),
            }
        else:
            data["active_job"] = None
        return data

    def delete(self, video_id: str) -> bool:
        path = self.dir / f"{video_id}.json"
        if not path.exists():
            return False
        path.unlink()
        folder = self.dir / video_id
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
        root = self._town_root()
        if root:
            clip = root / "bounce" / "clips" / video_id
            if clip.is_dir():
                shutil.rmtree(clip, ignore_errors=True)
        return True

    # --------------------------------------------------- check & auto-repair
    def _plan_for(self, video: Dict[str, Any]) -> Dict[str, Any]:
        valid_cast = self._valid_cast_ids()
        valid_sets = self._valid_set_ids()
        cast_map = video.get("cast_map") if isinstance(video.get("cast_map"), dict) else {}
        if not cast_map:
            prot = self._resolve_avatar(video.get("protagonist") or "red", valid_cast, "red")
            neighbor = self._resolve_avatar("mia" if prot != "mia" else "jax", valid_cast, "mia")
            cast_map = {"yo": prot, "amigo": neighbor}
        else:
            cast_map = {role: self._resolve_avatar(av, valid_cast, "red") for role, av in cast_map.items()}
        beats = video.get("beats") or []
        plan_beats = [
            self._sanitize_beat(b, idx, b.get("text", ""), str(b.get("set") or set_for(b.get("text"))), list(cast_map.keys()), valid_sets)
            for idx, b in enumerate(beats)
        ]
        return {"cast": cast_map, "beats": plan_beats}

    def _run_check_cli(self, root: Path, video_id: str) -> Tuple[int, List[str], int]:
        py = self._town_python()
        done = subprocess.run(
            [py, "make_video.py", "check", video_id],
            cwd=str(root), capture_output=True, text=True, timeout=180,
        )
        out = (done.stdout or "") + "\n" + (done.stderr or "")
        problems: List[str] = []
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("- ") or "PICTURE:" in s:
                problems.append(s.lstrip("- ").strip())
        m = re.search(r"(\d+)\s+problem\(s\)", out)
        count = int(m.group(1)) if m else len(problems)
        return count, problems, done.returncode

    def _apply_deterministic_fixes(self, plan: Dict[str, Any], raw_output: str) -> int:
        beats = plan["beats"]
        cast_roles = list(plan["cast"].keys())
        primary = cast_roles[0] if cast_roles else "yo"
        fixed = 0

        # Parse beat-tagged messages from check output.
        cur_beat: Optional[int] = None
        for line in raw_output.splitlines():
            m_head = re.match(r"beat\s+(\d+)\s+", line.strip())
            if m_head:
                cur_beat = int(m_head.group(1))
                if "PICTURE:" in line and 0 <= cur_beat < len(beats):
                    b = beats[cur_beat]
                    plain = _plain(b.get("text", ""))
                    for words, patch in PICTURE_REPAIRS:
                        if any(re.search(rf"\b{re.escape(w)}\b", plain) for w in words):
                            if "set" in patch:
                                b["set"] = patch["set"]
                            if "bus" in patch:
                                b["bus"] = patch["bus"]
                            if "life" in patch:
                                b["life"] = patch["life"]
                            if "creature" in patch:
                                tks = b.setdefault("turkeys", [])
                                style = patch["creature"]
                                if not any(str(t.get("style", "")).startswith(style) for t in tks):
                                    tks.append({
                                        "id": f"cr_{style}",
                                        "style": style,
                                        "at": [4.0, -4.0, 0.0],
                                        "scale": float(patch.get("scale") or 1.0),
                                    })
                            if "prop" in patch:
                                props = b.setdefault("props", [])
                                if not any(p.get("prop") == patch["prop"] for p in props):
                                    props.append({"prop": patch["prop"], "name": patch["prop"], "pos": [-6.0, -5.5, 0.0]})
                            if "do" in patch:
                                act = {"who": primary, "at": "w0", **patch}
                                b.setdefault("do", []).append(act)
                            fixed += 1
                continue

            if cur_beat is None or not (0 <= cur_beat < len(beats)):
                continue
            s = line.strip()
            if not s.startswith("- "):
                continue
            b = beats[cur_beat]
            if "BACK" in s:
                m_sub = re.search(r"BACK:\s*(\w+)", s)
                subj = m_sub.group(1) if m_sub and m_sub.group(1) in cast_roles else primary
                for role in b.get("place", {}):
                    b["place"][role][2] = 0.0
                for d in b.get("do", []):
                    if d.get("who") == subj and d.get("do") in ("run", "walk", "scurry") and isinstance(d.get("to"), list):
                        # Ensure runner moves toward the +y camera side so face stays < 70 deg from lens.
                        px, py = b["place"].get(subj, [0.0, 0.0, 0.0])[:2]
                        if py > -2.0:
                            b["place"][subj][1] = -4.5
                        d["to"][1] = max(d["to"][1], b["place"][subj][1] + 5.5)
                        if abs(d["to"][0] - b["place"][subj][0]) > 4.0:
                            d["to"][0] = round(b["place"][subj][0] + (3.0 if d["to"][0] > b["place"][subj][0] else -3.0), 2)
                b["shots"] = [
                    {"at": 0, "on": subj, "size": "medium", "height": "chest", "az": 15, "follow": True},
                    {"at": "w4", "on": subj, "size": "medium", "height": "chest", "az": -15, "follow": True},
                ]
                fixed += 1
            elif "BLOCK" in s or "INSIDE" in s:
                b["shots"] = [
                    {"at": 0, "on": primary, "size": "medium", "height": "chest", "az": 25, "follow": True},
                    {"at": "w4", "on": primary, "size": "medium", "height": "chest", "az": -25, "follow": True},
                ]
                roles = list(b.get("place", {}).keys())
                for idx, role in enumerate(roles[1:], 1):
                    b["place"][role][0] = round((-1 if idx % 2 else 1) * (5.5 + idx * 2.0), 2)
                for pr in b.get("props", []):
                    if isinstance(pr.get("pos"), list):
                        pr["pos"] = [-6.5, -6.0, pr["pos"][2] if len(pr["pos"]) > 2 else 0.0]
                fixed += 1
            elif "EDGE" in s or "TINY" in s:
                m_sub = re.search(r"(?:EDGE|TINY):\s*(\w+)", s)
                subj = m_sub.group(1) if m_sub and m_sub.group(1) in cast_roles else primary
                b["shots"] = [
                    {"at": 0, "on": subj, "size": "medium", "height": "chest", "az": 15, "follow": True},
                    {"at": "w4", "on": subj, "size": "medium", "height": "chest", "az": -15, "follow": True},
                ]
                fixed += 1
            elif "bodies overlap" in s or "CLIP" in s:
                roles = list(b.get("place", {}).keys())
                for idx, role in enumerate(roles):
                    b["place"][role][0] = round((idx - (len(roles) - 1) / 2.0) * 6.5, 2)
                    b["place"][role][1] = round((idx % 2) * 2.5, 2)
                for d in b.get("do", []):
                    if d.get("do") in ("run", "walk", "scurry") and isinstance(d.get("to"), list):
                        r_idx = roles.index(d["who"]) if d.get("who") in roles else 0
                        d["to"][0] = round((r_idx - (len(roles) - 1) / 2.0) * 6.5, 2)
                b["life"] = [0, 0] if "CLIP" in s else b.get("life", [2, 1])
                fixed += 1
            elif "max 3 s" in s or ("is " in s and "long" in s):
                nwords = max(4, len(str(b.get("text") or "").split()))
                cuts = [{"at": 0, "on": primary, "size": "medium", "height": "chest", "az": 15, "follow": True}]
                for wi in range(4, nwords, 4):
                    az = -20 if (wi // 4) % 2 else 20
                    sz = "close" if (wi // 4) % 3 == 2 else "medium"
                    cuts.append({"at": f"w{wi}", "on": primary, "size": sz, "height": "chest", "az": az, "follow": True})
                b["shots"] = cuts
                fixed += 1
            elif "HOOK:" in s:
                b.setdefault("place", {})[primary] = [-3.5, -5.0, -35.0]
                b["do"] = [{"who": primary, "do": "run", "to": [1.0, 1.5], "at": "w0"}] + list(b.get("do") or [])
                fixed += 1
        return fixed

    def check_video(self, video_id: str, auto_fix: bool = True, update_stage: bool = True) -> Dict[str, Any]:
        root = self._writable_town_root()
        if not root:
            raise RuntimeError("El motor Town integrado no está disponible.")
        t0 = time.time()
        video = self.load(video_id)
        clip_dir = root / "bounce" / "clips" / video_id
        clip_dir.mkdir(parents=True, exist_ok=True)
        plan = self._plan_for(video)
        self._write_export(clip_dir, video.get("script") or "", plan)
        if update_stage:
            self._update_stage(
                video_id,
                "render",
                status="running",
                step="check",
                detail="Validando cámara, objetos y colisiones…",
                percent=20,
                started_at=t0,
            )

        py = self._town_python()
        total_fixed = 0
        problems: List[str] = []
        count = 0
        passes = 3 if auto_fix else 1
        for pass_idx in range(passes):
            if update_stage:
                self._update_stage(
                    video_id,
                    "render",
                    status="running",
                    step="check",
                    detail=f"Validando escena (pasada {pass_idx + 1}/{passes})…",
                    percent=20 + pass_idx * 25,
                )
            done = subprocess.run(
                [py, "make_video.py", "check", video_id],
                cwd=str(root), capture_output=True, text=True, timeout=180,
            )
            raw_out = (done.stdout or "") + "\n" + (done.stderr or "")
            problems = [
                line.strip().lstrip("- ").strip()
                for line in raw_out.splitlines()
                if line.strip().startswith("- ") or "PICTURE:" in line
            ]
            m = re.search(r"(\d+)\s+problem\(s\)", raw_out)
            count = int(m.group(1)) if m else len(problems)
            if count == 0 or not auto_fix:
                break
            fixed = self._apply_deterministic_fixes(plan, raw_out)
            if fixed == 0:
                break
            total_fixed += fixed
            self._write_export(clip_dir, video.get("script") or "", plan)

        # Persist repaired beats back to the saved video JSON.
        video = self.load(video_id)
        video["beats"] = plan["beats"]
        video["cast_map"] = plan["cast"]
        video["check"] = {"problems_count": count, "problems": problems, "fixed": total_fixed}
        self._write(video)
        self._write_export(self.dir / video_id, video.get("script") or "", plan)
        if update_stage:
            t1 = time.time()
            summary = (
                f"Validación OK: 0 problemas ({total_fixed} auto-ajustes) · {t1 - t0:.1f}s"
                if count == 0
                else f"Validación: {count} aviso(s) tras {total_fixed} auto-ajustes · {t1 - t0:.1f}s"
            )
            self._update_stage(
                video_id,
                "render",
                status="done",
                step="check_listo",
                detail=summary,
                percent=100 if self.video_file(video_id) else 25,
                started_at=t0,
                ended_at=t1,
            )
        return {"ok": True, "problems_count": count, "problems": problems, "fixed": total_fixed, "video": self.load(video_id)}

    # ---------------------------------------------------------------- export
    def export(self, video_id: str, engine_dir: str = "") -> Dict[str, Any]:
        video = self.load(video_id)
        beats = video.get("beats") or []
        if not beats:
            raise RuntimeError("El video no tiene beats.")
        script = video.get("script") or " ".join(beat["text"] for beat in beats)
        plan = self._plan_for(video)
        folder = self.dir / video_id
        folder.mkdir(parents=True, exist_ok=True)
        paths = self._write_export(folder, script, plan)
        return {"ok": True, "id": video_id, "paths": paths, "folder": str(folder)}

    # ---------------------------------------------------------------- sheets
    def sheets(self, video_id: str) -> List[str]:
        folders = [self.dir / video_id]
        root = self._town_root()
        if root:
            folders.append(root / "bounce" / "clips" / video_id)
        names: List[str] = []
        for folder in folders:
            if folder.is_dir():
                for p in sorted(folder.glob("sheet_*.jpg")):
                    if p.name not in names:
                        names.append(p.name)
        return names

    def sheet_file(self, video_id: str, name: str) -> Path:
        if not re.fullmatch(r"sheet_[A-Za-z0-9_-]+\.jpg", name or ""):
            raise FileNotFoundError(name)
        local = self.dir / video_id / name
        if local.is_file():
            return local
        root = self._town_root()
        if root:
            cand = root / "bounce" / "clips" / video_id / name
            if cand.is_file():
                return cand
        raise FileNotFoundError(name)

    # ---------------------------------------------------------------- render
    def video_file(self, video_id: str) -> Optional[Path]:
        local = self.dir / video_id / "out.mp4"
        if local.exists():
            return local
        root = self._town_root()
        if root:
            engine_clip = root / "bounce" / "clips" / video_id / "out.mp4"
            if engine_clip.exists():
                return engine_clip
        return None

    def _set_clip_render(self, video_id: str, render: Dict[str, Any]) -> None:
        try:
            video = self.load(video_id)
            video["render"] = render
            self._write(video)
        except Exception:
            pass

    def _apply_music(self, clip_dir: Path, music_asset_id: str) -> None:
        audio_dir = clip_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        for old in audio_dir.glob("music*"):
            try:
                old.unlink()
            except OSError:
                pass
        if not music_asset_id or self.assets is None:
            return
        try:
            asset = self.assets.get(music_asset_id)
            fname = asset.get("file") or ""
            if fname:
                src = self.assets.file_path(fname)
                shutil.copyfile(src, audio_dir / f"music{src.suffix.lower()}")
        except Exception:
            pass

    def _apply_custom_voice(self, clip_dir: Path, data_url: str) -> bool:
        if not data_url or "," not in data_url or not data_url.startswith("data:audio/"):
            return False
        header, encoded = data_url.split(",", 1)
        mime = header[5:].split(";", 1)[0].lower()
        ext = ".mp3" if "mpeg" in mime or "mp3" in mime else (".ogg" if "ogg" in mime else ".wav")
        raw = base64.b64decode(encoded, validate=True)
        audio_dir = clip_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        for old in list(audio_dir.glob("vo_raw*")):
            old.unlink()
        (audio_dir / f"vo_raw{ext}").write_bytes(raw)
        return True

    def start_render(
        self,
        video_id: str,
        *,
        quality: str = "preview",
        voice: str = "",
        music_asset_id: str = "",
        custom_voice_data_url: str = "",
    ) -> Dict[str, Any]:
        return self._start_render(
            video_id,
            quality="final" if quality == "final" else "preview",
            voice=voice,
            music_asset_id=music_asset_id,
            custom_voice_data_url=custom_voice_data_url,
            wait_state=True,
        )

    def _start_render(
        self,
        video_id: str,
        *,
        quality: str = "preview",
        voice: str = "",
        music_asset_id: str = "",
        custom_voice_data_url: str = "",
        wait_state: bool = True,
    ) -> Dict[str, Any]:
        now = time.time()
        detail = f"Preparando escena y validación ({quality})…"
        if wait_state:
            with self._lock:
                if self._state["running"]:
                    return {"state": "rendering", "progress": 0, "label": "Otro video se está generando."}
                self._state = {
                    **self._empty_state(),
                    "running": True,
                    "phase": "render",
                    "tab": "render",
                    "step": "preparando",
                    "label": f"Iniciando render ({quality})…",
                    "detail": detail,
                    "percent": 5,
                    "started": now,
                    "elapsed_s": 0.0,
                    "video_id": video_id,
                    "log": [],
                }
        render = {"state": "rendering", "quality": quality, "progress": 5, "label": detail, "output": ""}
        self._set_clip_render(video_id, render)
        self._update_stage(
            video_id,
            "render",
            status="running",
            step="preparando",
            detail=detail,
            percent=5,
            started_at=now,
            ended_at=0.0,
            error="",
        )
        threading.Thread(
            target=self._render_run,
            args=(video_id, quality, voice, music_asset_id, custom_voice_data_url),
            daemon=True,
        ).start()
        return render

    def run_post(self, video_id: str, music_asset_id: str = "") -> Dict[str, Any]:
        """Re-run post-processing (music + captions + mix) without re-rendering 3D."""
        now = time.time()
        detail = "Re-mezclando música, SFX y subtítulos…"
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Hay otro proceso en progreso.")
            self._state = {
                **self._empty_state(),
                "running": True,
                "phase": "post",
                "tab": "render",
                "step": "post",
                "label": "Actualizando audio y subtítulos…",
                "detail": detail,
                "percent": 25,
                "started": now,
                "elapsed_s": 0.0,
                "video_id": video_id,
                "log": [],
            }
        self._update_stage(
            video_id,
            "render",
            status="running",
            step="post",
            detail=detail,
            percent=25,
            started_at=now,
            ended_at=0.0,
            error="",
        )
        threading.Thread(target=self._post_worker, args=(video_id, music_asset_id), daemon=True).start()
        return {"ok": True, "status": self.status()}

    def _post_worker(self, video_id: str, music_asset_id: str) -> None:
        t0 = time.time()
        try:
            root = self._writable_town_root()
            ffmpeg = self._ffmpeg_exe()
            if not root or not ffmpeg:
                raise RuntimeError("Falta el motor o FFmpeg para re-mezclar.")
            video = self.load(video_id)
            if music_asset_id != "":
                video["music_asset_id"] = music_asset_id
                self._write(video)
            clip_dir = root / "bounce" / "clips" / video_id
            self._apply_music(clip_dir, video.get("music_asset_id") or "")
            env = dict(os.environ, PATH=f"{Path(ffmpeg).parent};{os.getenv('PATH', '')}", PYTHONUNBUFFERED="1")

            def _on_post_line(line: str) -> None:
                low = line.lower()
                if "joining frames" in low:
                    msg, pct = "Post-proceso: preparando frames…", 35
                elif "burning captions" in low:
                    msg, pct = "Post-proceso: quemando subtítulos palabra por palabra…", 55
                elif "mixing audio" in low:
                    msg, pct = "Post-proceso: mezclando voz, SFX y música…", 75
                elif "encoding final" in low:
                    msg, pct = "Post-proceso: codificando MP4 final…", 90
                elif "done ->" in low:
                    msg, pct = "Finalizando archivo MP4…", 98
                else:
                    return
                self._progress("post", msg, pct, phase="post", tab="render", detail=msg)
                self._update_stage(video_id, "render", status="running", step="post", detail=msg, percent=pct)

            self._run_town_stream(self._town_python(), root, ["make_video.py", "post", video_id], env, on_line=_on_post_line)
            out = clip_dir / "out.mp4"
            if not out.exists():
                raise RuntimeError("No se generó out.mp4 en post-proceso.")
            folder = self.dir / video_id
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(out, folder / "out.mp4")
            t1 = time.time()
            self._set_clip_render(video_id, {
                "state": "ready", "quality": (video.get("render") or {}).get("quality") or "preview",
                "progress": 100, "label": "Audio y subtítulos actualizados", "output": str(folder / "out.mp4"),
            })
            self._update_stage(
                video_id,
                "render",
                status="done",
                step="listo",
                detail=f"Audio y subtítulos listos ({t1 - t0:.1f}s)",
                percent=100,
                ended_at=t1,
            )
            self._finish_render_state(video_id, ok=True, label="Audio y subtítulos listos")
        except Exception as exc:
            self._set_clip_render(video_id, {"state": "error", "label": str(exc)[:300], "progress": 0})
            self._update_stage(video_id, "render", status="error", step="error", detail=str(exc)[:180], ended_at=time.time(), error=str(exc))
            self._finish_render_state(video_id, ok=False, label="Error en post-proceso")

    def _ensure_spanish_voice(self, root: Path, voice_name: str = "") -> None:
        settings_path = root / "settings.json"
        try:
            cfg = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
        except Exception:
            cfg = {}
        voice = cfg.get("voice") if isinstance(cfg.get("voice"), dict) else {}
        voice.setdefault("provider", "edge")
        voice.setdefault("speed", 1.1)
        name = (voice_name or "").strip()
        if name.lower().startswith("sc-"):
            # Local voice: the id says which Supertonic voice to use.
            voice["provider"] = "supertonic"
            voice["supertonic_voice"] = name[3:].upper() or "F1"
        elif name.lower().startswith("es-"):
            voice["provider"] = "edge"
            voice["edge_voice"] = name
        elif voice.get("provider") == "edge" or not voice.get("provider"):
            if not str(voice.get("edge_voice") or "").lower().startswith("es-"):
                voice["edge_voice"] = "es-MX-DaliaNeural"
        cfg["voice"] = voice
        cfg.setdefault("render_jobs", 3)
        try:
            settings_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _render_run(
        self,
        video_id: str,
        quality: str = "preview",
        voice: str = "",
        music_asset_id: str = "",
        custom_voice_data_url: str = "",
    ) -> None:
        t0 = time.time()
        root = self._writable_town_root()
        if not root:
            err = "Motor Town no encontrado."
            self._set_clip_render(video_id, {"state": "unavailable", "label": err})
            self._update_stage(video_id, "render", status="error", step="error", detail=err, ended_at=time.time(), error=err)
            self._finish_render_state(video_id, ok=False, label=err)
            return
        blender = self._blender_exe()
        ffmpeg = self._ffmpeg_exe()
        if not blender or not ffmpeg:
            missing = "Blender" if not blender else "FFmpeg"
            err = f"Falta {missing}."
            self._set_clip_render(video_id, {"state": "unavailable", "label": err})
            self._update_stage(video_id, "render", status="error", step="error", detail=err, ended_at=time.time(), error=err)
            self._finish_render_state(video_id, ok=False, label=err)
            return
        try:
            video = self.load(video_id)
            if voice:
                video["voice"] = voice
            if music_asset_id != "":
                video["music_asset_id"] = music_asset_id
            self._write(video)

            chk_msg = "Check: validando cámara, objetos y colisiones…"
            self._progress("check", "Validando escena…", 10, phase="render", tab="render", detail=chk_msg)
            self._update_stage(video_id, "render", status="running", step="check", detail=chk_msg, percent=10, started_at=t0)
            checked = self.check_video(video_id, auto_fix=True, update_stage=False)
            video = checked["video"]

            folder = self.dir / video_id
            folder.mkdir(parents=True, exist_ok=True)
            clip_dir = root / "bounce" / "clips" / video_id
            clip_dir.mkdir(parents=True, exist_ok=True)
            (clip_dir / "audio").mkdir(parents=True, exist_ok=True)

            self._apply_music(clip_dir, video.get("music_asset_id") or "")
            has_custom_voice = False
            try:
                has_custom_voice = self._apply_custom_voice(clip_dir, custom_voice_data_url)
            except (binascii.Error, ValueError):
                has_custom_voice = False

            self._ensure_spanish_voice(root, video.get("voice") or "")
            env = dict(
                os.environ,
                BLENDER=blender,
                PATH=f"{Path(ffmpeg).parent};{os.getenv('PATH', '')}",
                PYTHONUNBUFFERED="1",
                # Same model folder as the app: the engine must not guess its own path.
                SUPERTONIC_CACHE_DIR=str(supertonic_models_dir()),
            )
            py = self._town_python()
            seconds = video.get("seconds") or 45

            vo_msg = f"Voz: generando narración en español ({voice_label(video.get('voice') or '')})…"
            self._progress("voz", "Generando narración…", 18, phase="render", tab="render", detail=vo_msg)
            self._update_stage(video_id, "render", status="running", step="voz", detail=vo_msg, percent=18)
            self._set_clip_render(video_id, {"state": "rendering", "quality": quality, "progress": 18, "label": vo_msg})
            voice_cmd = ["make_video.py", "voice", video_id, "--target", str(seconds)]
            if not has_custom_voice:
                voice_cmd.append("--redo")

            def _on_voice_line(line: str) -> None:
                upd = voice_progress(line)
                if not upd:
                    return
                title, m_txt, pct = upd
                self._progress("voz", title, pct, phase="render", tab="render", detail=m_txt)
                self._update_stage(video_id, "render", status="running", step="voz", detail=m_txt, percent=pct)

            self._run_town_stream(py, root, voice_cmd, env, on_line=_on_voice_line)

            cmd = "final" if quality == "final" else "preview"
            total_segs = max(1, len(video.get("beats") or []))
            q_label = "1080×1920 Final" if quality == "final" else "540×960 Preview"
            start_msg = f"Render 3D ({q_label}): preparando Blender (0/{total_segs} segmentos)…"
            self._progress("render", f"Renderizando ({q_label})…", 32, phase="render", tab="render", detail=start_msg)
            self._update_stage(video_id, "render", status="running", step="blender", detail=start_msg, percent=32)
            self._set_clip_render(video_id, {"state": "rendering", "quality": quality, "progress": 32, "label": start_msg})

            seg_counter = {"done": 0}

            def _on_render_line(line: str) -> None:
                m_seg = re.match(r"segment\s+(\d+)\s+(\S+)\s+(ok|FAILED)", line.strip())
                low = line.lower()
                if m_seg:
                    seg_name = m_seg.group(2)
                    status_seg = m_seg.group(3)
                    if status_seg == "ok":
                        seg_counter["done"] += 1
                        done_n = seg_counter["done"]
                        pct = 32 + int(53 * min(done_n, total_segs) / total_segs)
                        detail = f"Render 3D ({q_label}): segmento {done_n}/{total_segs} ({seg_name}) listo"
                        self._progress("blender", f"Segmento {done_n}/{total_segs}", pct, phase="render", tab="render", detail=detail)
                        self._update_stage(video_id, "render", status="running", step="blender", detail=detail, percent=pct)
                    else:
                        detail = f"Segmento {seg_name} falló en Blender"
                        self._progress("blender", detail, 32, phase="render", tab="render", detail=detail)
                elif "joining frames" in low:
                    detail = "Post-proceso: uniendo frames y color grading…"
                    self._progress("grading", "Color grading…", 87, phase="render", tab="render", detail=detail)
                    self._update_stage(video_id, "render", status="running", step="grading", detail=detail, percent=87)
                elif "burning captions" in low:
                    detail = "Post-proceso: quemando subtítulos palabra por palabra…"
                    self._progress("subtitulos", "Subtítulos…", 91, phase="render", tab="render", detail=detail)
                    self._update_stage(video_id, "render", status="running", step="subtitulos", detail=detail, percent=91)
                elif "mixing audio" in low:
                    detail = "Post-proceso: mezclando voz, SFX y música…"
                    self._progress("audio", "Mezclando audio…", 94, phase="render", tab="render", detail=detail)
                    self._update_stage(video_id, "render", status="running", step="audio", detail=detail, percent=94)
                elif "encoding final" in low:
                    detail = "Post-proceso: codificando MP4 y hojas de contacto…"
                    self._progress("encode", "Codificando MP4…", 97, phase="render", tab="render", detail=detail)
                    self._update_stage(video_id, "render", status="running", step="encode", detail=detail, percent=97)
                elif "done ->" in low:
                    detail = "QC: verificando frames vacíos…"
                    self._progress("qc", "Verificando frames…", 99, phase="render", tab="render", detail=detail)

            self._run_town_stream(py, root, ["make_video.py", cmd, video_id], env, on_line=_on_render_line)

            out = clip_dir / "out.mp4"
            if not out.exists():
                raise RuntimeError("El motor no devolvió out.mp4.")
            shutil.copyfile(out, folder / "out.mp4")
            copied_sheets = 0
            for sheet in clip_dir.glob("sheet_*.jpg"):
                shutil.copyfile(sheet, folder / sheet.name)
                copied_sheets += 1

            t1 = time.time()
            done_detail = f"Video {quality} listo ({copied_sheets} hojas) en {t1 - t0:.1f}s"
            self._set_clip_render(video_id, {
                "state": "ready", "quality": quality, "progress": 100,
                "label": done_detail, "output": str(folder / "out.mp4"),
            })
            self._update_stage(
                video_id,
                "render",
                status="done",
                step="listo",
                detail=done_detail,
                percent=100,
                started_at=t0,
                ended_at=t1,
            )
            self._log("render", f"out.mp4 ({quality}) listo: {video_id}")
            self._finish_render_state(video_id, ok=True, label=done_detail)
        except Exception as exc:
            err = str(exc)
            self._set_clip_render(video_id, {"state": "error", "quality": quality, "label": err[:300], "progress": 0})
            self._update_stage(
                video_id,
                "render",
                status="error",
                step="error",
                detail=f"Error: {err[:180]}",
                ended_at=time.time(),
                error=err,
            )
            self._log("error", f"Render: {err}")
            self._finish_render_state(video_id, ok=False, label="Error al renderizar", error=err)

    def _finish_render_state(self, video_id: str, ok: bool, label: str, error: Optional[str] = None) -> None:
        with self._lock:
            self._state.update({
                "running": False,
                "phase": self._state.get("phase") or "render",
                "tab": "render",
                "step": "listo" if ok else "error",
                "label": label,
                "detail": label,
                "percent": 100 if ok else 0,
                "elapsed_s": round(max(0.0, time.time() - float(self._state.get("started") or time.time())), 1),
                "error": error,
                "video_id": video_id,
            })

    @staticmethod
    def _run_town_stream(
        py: str,
        root: Path,
        args: List[str],
        env: Dict[str, str],
        on_line: Optional[Any] = None,
    ) -> None:
        proc = subprocess.Popen(
            [py, *args],
            cwd=str(root),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        tail: List[str] = []
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.readline()
            if raw == "":
                break
            line = raw.rstrip("\r\n")
            if line:
                tail.append(line)
                if len(tail) > 50:
                    tail.pop(0)
                if on_line:
                    try:
                        on_line(line)
                    except Exception:
                        pass
        rc = proc.wait(timeout=3600)
        if rc != 0:
            snippet = " ".join(tail[-25:])
            raise RuntimeError("El motor de Town falló: " + snippet[:1800])

    @staticmethod
    def _write_export(folder: Path, script: str, plan: Dict[str, Any]) -> List[str]:
        folder.mkdir(parents=True, exist_ok=True)
        script_path = folder / "script.txt"
        plan_path = folder / "plan.json"
        story_path = folder / "story.py"
        script_path.write_text(script, encoding="utf-8")
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
        if not story_path.exists():
            story_path.write_text(STORY_STUB, encoding="utf-8")
        return [str(script_path), str(plan_path)]
