"""Story creator: a small agent pipeline over the local Ollama model.

A story is built from a description, a starting prompt, a category and the
participants (the voices that will read it). Each step is a separate agent:

    arquitecto -> premise, characters and scenes
    guionista  -> the lines of one scene, cast to the participants
    critico    -> narrative problems found in that scene
    personajes -> per-character consistency problems
    editor     -> rewrites only the scenes that got problems (one pass)

Categories are editable (label, brief and the extra system prompt used to steer
the story) and are stored next to the user settings. Finished stories are saved
as JSON in the stories folder so they can be played later; nothing is rendered
or synthesized here.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import threading
import time
import uuid
import wave
from array import array
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from .ai import (
        chat_json,
        gemini_model_ids,
        get_json,
        groq_model_ids,
        pick_provider_model,
    )
    from .settings import TTS_VOICES
    from .story_rules import (
        CATEGORIES as DEFAULT_CATEGORIES,
        CHARACTER_RULES,
        MAX_SPEAKING_CHARACTERS,
        NARRATIVE_CONTRACT,
        STORY_TEMPLATES,
        is_narrator_name,
    )
except ImportError:  # PyInstaller / direct script mode
    from core.logic.ai import (
        chat_json,
        gemini_model_ids,
        get_json,
        groq_model_ids,
        pick_provider_model,
    )
    from core.logic.settings import TTS_VOICES
    from core.logic.story_rules import (
        CATEGORIES as DEFAULT_CATEGORIES,
        CHARACTER_RULES,
        MAX_SPEAKING_CHARACTERS,
        NARRATIVE_CONTRACT,
        STORY_TEMPLATES,
        is_narrator_name,
    )


# Las categorías viven en story_rules.py: consigna, promesa y cierre de cada
# género se editan igual desde la app y se guardan junto a los ajustes.


DEFAULT_SCENES = 4
# Una escena ronda el minuto de narración, así que el tope de escenas tiene que
# cubrir la duración pedida: 40 escenas ≈ 40 minutos (145 palabras por minuto).
MAX_SCENES = 40
MAX_STORY_MINUTES = 40
MAX_PARTICIPANTS = 8
# Pausa entre bloques de voz y entre escenas, en segundos.
AUDIO_GAP = 0.2
AUDIO_SCENE_GAP = 0.6
# Un bloque de voz es un párrafo: varias líneas del mismo hablante se sintetizan
# juntas para que la lectura no suene cortada frase por frase.
AUDIO_BLOCK_CHARS = 900
AUDIO_BLOCK_LINES = 4
# Tasa única del WAV final: cubre los dos motores sin resamplear hacia abajo.
AUDIO_RATE = 44100
# Cada agente se reintenta: un JSON roto no debe tirar abajo toda la historia.
AGENT_ATTEMPTS = 3
# The creator prefers a small model: a story needs many calls and a local 3B
# answers several times faster than a 8 GB one, with no visible loss here.
FAST_MODELS = (
    "llama3.2:3b",
    "qwen2.5:3b",
    "llama3.2:1b",
    "qwen2.5:1.5b",
    "gemma3:1b",
)
# El orquestador planifica la historia (Nemotron si está instalado); un modelo
# enfocado a narrar escribe las escenas.
DEFAULT_ORCHESTRATOR = "deepseek-r1:8b"
DEFAULT_WRITER = "gemma2:9b"
PLANNER_HINTS = ("deepseek", "nemotron")
WRITER_MODELS = (
    "gemma2:9b",
    "gemma2",
    "mistral-nemo",
    "qwen2.5:7b",
    "qwen2.5:14b",
    "llama3.1:8b",
    "llama3:8b",
    "llama3",
    "gemma3:4b",
    "gemma3:12b",
    "qwen2.5:3b",
    "llama3.2:3b",
)
# Ritmo de lectura de la narración: convierte «N minutos» en escenas y palabras.
# Una escena ronda los dos minutos: menos escenas, párrafos más largos y menos
# llamadas (un modelo de 8B tarda varios minutos en cada una).
WORDS_PER_MINUTE = 145
WORDS_PER_SCENE = 290
# El log alimenta el progreso en vivo y los pasos guardados de la historia.
MAX_LOG = 200


def _slug(text: str, limit: int = 36) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return clean[:limit] or "historia"


def _text(value: Any, limit: int = 600) -> str:
    return " ".join(str(value or "").split())[:limit]


_PLACEHOLDERS = {
    "string", "texto", "nombre", "participante", "ejemplo", "...",
    "titulo", "título", "premisa", "objetivo", "descripcion", "descripción",
    "n/a", "na", "null", "none",
}


def _placeholder(value: Any) -> bool:
    """True si el modelo copió el ejemplo de la forma en vez del contenido."""
    text = _text(value, 300).strip(" .").lower()
    return not text or text in _PLACEHOLDERS


def _minutes(raw: Any) -> float:
    """Duración objetivo de la historia, en minutos."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 3.0
    return max(0.5, min(float(MAX_STORY_MINUTES), round(value, 1)))


def _scenes_for(minutes: float) -> int:
    # Medio hacia arriba, igual que Math.round en la UI: la duración tiene que
    # dar el mismo número de escenas en los dos lados.
    return max(1, min(MAX_SCENES, int(minutes * WORDS_PER_MINUTE / WORDS_PER_SCENE + 0.5)))


def _words_for(minutes: float) -> int:
    return int(round(minutes * WORDS_PER_MINUTE))


def _unusable_model(name: str) -> bool:
    """Embeddings y modelos diminutos no sirven para escribir una historia."""
    text = str(name or "").lower()
    base = text.split(":", 1)[0]
    if "embed" in base or base.endswith("bge"):
        return True
    return bool(re.search(r"[:._-](1|1\.5|1\.7|2)b\b", text))


def _model_billions(name: str) -> float:
    """Tamaño aproximado leído del tag (llama3:70b -> 70)."""
    tag = str(name or "").lower().split(":", 1)[-1]
    match = re.search(r"(\d+(?:\.\d+)?)b\b", tag)
    return float(match.group(1)) if match else 0.0


def _plan_characters(raw: Any, limit: int = MAX_SPEAKING_CHARACTERS) -> List[Dict[str, str]]:
    """Personajes que hablan: sin narrador, sin repetidos y con tope.

    El plan suele colar un personaje llamado «Narrador» y a veces repite nombres.
    Acá queda sólo quien puede tener voz propia.
    """
    out: List[Dict[str, str]] = []
    seen = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("nombre") or item.get("name"), 60)
        if not name or _placeholder(name) or is_narrator_name(name):
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        description = _text(
            item.get("descripcion") or item.get("personalidad"), 220
        )
        out.append(
            {
                "nombre": name,
                "genero": _text(item.get("genero") or item.get("gender"), 20),
                "rol": _text(item.get("rol") or item.get("role"), 40) or "secundario",
                "descripcion": description,
                "personalidad": description,
            }
        )
    return out[: max(1, limit)]


def _bind_lines(
    lines: List[Dict[str, str]], participants: List[Dict[str, str]]
) -> List[Dict[str, str]]:
    """Ata cada línea a un participante real; un nombre inventado va al narrador."""
    exact = {item["name"].lower(): item["name"] for item in participants}
    narrator = next(
        (item["name"] for item in participants if item["role"] == "narrador"),
        participants[0]["name"] if participants else "Narrador",
    )
    bound: List[Dict[str, str]] = []
    for line in lines:
        speaker = exact.get(str(line.get("participant") or "").strip().lower(), narrator)
        text = _text(line.get("text"), 1200)
        if text:
            bound.append({"participant": speaker, "text": text})
    return bound


def _participants(raw: Any) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name"), 60)
        voice = _text(item.get("voice"), 40)
        if not name or not voice:
            continue
        role = str(item.get("role") or "").lower()
        description = _text(
            item.get("description") or item.get("personalidad") or item.get("personality"),
            240,
        )
        gender_raw = str(item.get("gender") or item.get("genero") or "").strip().lower()
        if gender_raw.startswith("f") or gender_raw in ("femenino", "female", "mujer"):
            gender = "femenino"
        elif gender_raw.startswith("m") or gender_raw in ("masculino", "male", "hombre"):
            gender = "masculino"
        else:
            gender = ""
        out.append(
            {
                "name": name,
                "voice": voice,
                "role": "narrador" if role.startswith("narra") else "personaje",
                "personality": description,
                "description": description,
                "gender": gender,
            }
        )
    return out[:MAX_PARTICIPANTS]


def _cast_block(participants: List[Dict[str, str]]) -> str:
    rows = []
    for item in participants:
        detail = f" ({item.get('description') or item.get('personality')})" if (
            item.get("description") or item.get("personality")
        ) else ""
        gender = f" · género: {item['gender']}" if item.get("gender") else ""
        rows.append(f"- {item['name']} · rol: {item['role']}{gender}{detail}")
    return "\n".join(rows)


def _voice_block(participants: List[Dict[str, str]]) -> str:
    """Personalidad de cada voz: el guionista tiene que respetarla."""
    rows = []
    for item in participants:
        personality = item.get("description") or item.get("personality") or (
            "sin rasgos definidos: deducilos de la premisa y mantenelos iguales"
        )
        gender = f" ({item['gender']})" if item.get("gender") else ""
        rows.append(f"- {item['name']} · {item['role']}{gender} · {personality}")
    return "\n".join(rows)


def _state_block(state: Optional[List[Dict[str, Any]]], limit: int = 12) -> str:
    """Lo que ya ocurrió, en una línea por escena, más el último cierre."""
    if not state:
        return ""
    rows = []
    for item in state[-limit:]:
        summary = _text(item.get("resumen"), 300)
        if summary:
            rows.append(
                f"- Escena {item.get('numero')} «{_text(item.get('titulo'), 80)}»: "
                f"{summary}"
            )
    if not rows:
        return ""
    text = "Lo que ya ocurrió (no lo repitas ni lo contradigas):\n" + "\n".join(rows) + "\n"
    last_line = _text(state[-1].get("last_line"), 240)
    if last_line:
        text += f"\nÚltima línea de la escena anterior: «{last_line}»\n\n"
    return text


def _speakable(text: Any, limit: int = 1200) -> str:
    """Texto listo para la voz: sin cortes a mitad de frase."""
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    cut = clean[:limit]
    for mark in (". ", "! ", "? ", "… ", "; ", ": "):
        position = cut.rfind(mark)
        if position > limit * 0.4:
            return cut[: position + 1].strip()
    return cut.rsplit(" ", 1)[0].strip()


def _end_sentence(text: str) -> str:
    clean = " ".join(str(text or "").split())
    if not clean:
        return ""
    return clean if clean[-1] in ".!?…\"'»" else clean + "."


def _audio_blocks(story: Dict[str, Any]) -> List[tuple]:
    """Agrupa las líneas en párrafos por voz antes de sintetizar.

    Sintetizar cada línea por separado obliga al motor a arrancar entonación en
    cada frase y deja pausas largas: la historia suena cortada. Un párrafo por
    hablante suena natural y reduce las llamadas al motor.
    """
    blocks: List[tuple] = []
    for scene in story.get("scenes") or []:
        parts: List[str] = []
        voice = ""
        for line in scene.get("lines") or []:
            text = _speakable(line.get("text"), AUDIO_BLOCK_CHARS)
            if not text:
                continue
            line_voice = str(line.get("voice") or "")
            joined = len(" ".join(parts))
            if parts and (
                line_voice != voice
                or len(parts) >= AUDIO_BLOCK_LINES
                or joined + len(text) > AUDIO_BLOCK_CHARS
            ):
                blocks.append((_end_sentence(" ".join(parts)), voice, AUDIO_GAP))
                parts = []
            voice = line_voice or voice
            parts.append(_end_sentence(text))
        if parts:
            blocks.append((_end_sentence(" ".join(parts)), voice, AUDIO_SCENE_GAP))
    return blocks


def _scene_skeleton(count: int) -> str:
    """Esqueleto con todas las escenas: los modelos copian la cantidad que ven."""
    total = max(1, min(MAX_SCENES, int(count)))
    return ", ".join(
        f'{{"numero": {index}, "titulo": "", "objetivo": ""}}'
        for index in range(1, total + 1)
    )


def _script_lines(data: Any) -> List[Dict[str, str]]:
    """Lee las líneas de la escena como vengan (líneas, líneas con dos puntos)."""
    raw_lines = None
    for key in ("lineas", "lines", "diálogo", "dialogo", "intervenciones", "bloques"):
        value = data.get(key) if isinstance(data, dict) else None
        if isinstance(value, list) and value:
            raw_lines = value
            break
    lines: List[Dict[str, str]] = []
    placeholders = {"string", "texto", "nombre", "participante", "ejemplo", "..."}
    for item in raw_lines or []:
        # Modelos chicos devuelven a veces ["Narrador: texto", ...].
        if isinstance(item, str):
            speaker, _, rest = item.partition(":")
            speaker, text = _text(speaker, 60), _text(rest or item, 1200)
            if speaker and text and text.lower() not in placeholders:
                lines.append({"participant": speaker, "text": text})
            continue
        if not isinstance(item, dict):
            continue
        speaker = _text(item.get("participante") or item.get("participant"), 60)
        text = _text(item.get("texto") or item.get("text"), 1200)
        # El ejemplo de la forma («string») no es una línea de la historia.
        if text.lower() in placeholders:
            continue
        if speaker and text:
            lines.append({"participant": speaker, "text": text})
    return lines


def _story_checks(story: Dict[str, Any]) -> List[str]:
    """Problemas objetivos de una historia armada, sin usar el modelo."""
    problems: List[str] = []
    scenes = [item for item in story.get("scenes") or [] if isinstance(item, dict)]
    participants = [
        item for item in story.get("participants") or [] if isinstance(item, dict)
    ]
    if not scenes:
        return ["La historia no tiene escenas."]
    if not any(item.get("role") == "narrador" for item in participants):
        problems.append("Falta el narrador.")
    speakers = [item for item in participants if item.get("role") == "personaje"]
    if any(is_narrator_name(item.get("name")) for item in speakers):
        problems.append("El narrador aparece como personaje.")
    if len(speakers) > MAX_SPEAKING_CHARACTERS:
        problems.append(
            f"{len(speakers)} personajes con voz: el máximo es "
            f"{MAX_SPEAKING_CHARACTERS}."
        )
    names = {str(item.get("name") or "").lower() for item in participants}
    unknown = set()
    empty = 0
    for scene in scenes:
        lines = [
            line
            for line in scene.get("lines") or []
            if str(line.get("text") or "").strip()
        ]
        if not lines:
            empty += 1
        for line in lines:
            speaker = str(line.get("participant") or "").lower()
            if speaker not in names:
                unknown.add(str(line.get("participant") or "?"))
        if not str(scene.get("summary") or "").strip():
            problems.append(
                f"La escena {scene.get('number') or '?'} no dejó un hecho concreto."
            )
    if empty:
        problems.append(f"{empty} escena(s) sin líneas.")
    if unknown:
        problems.append("Hablan fuera del reparto: " + ", ".join(sorted(unknown)[:3]) + ".")
    summaries = [" ".join(str(item.get("summary") or "").lower().split()) for item in scenes]
    if len(scenes) > 1 and len(set(summaries)) < len(summaries):
        problems.append("Dos escenas cierran con el mismo hecho: la trama no avanza.")
    return problems


def _fallback_summary(scene: Dict[str, Any]) -> str:
    """Sin resumen del orquestador, el cierre de la escena sirve de estado."""
    for line in reversed(scene.get("lines") or []):
        text = _text(line.get("text"), 300)
        if text:
            return text
    return ""


def _normalize_categories(raw: Any) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        label = _text(item.get("label"), 60)
        if not label:
            continue
        key = re.sub(r"[^a-z0-9]+", "-", str(item.get("id") or label).lower()).strip("-")
        key = (key[:40] or "categoria")
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "id": key,
                "label": label,
                "brief": _text(item.get("brief"), 400),
                "prompt": _text(item.get("prompt"), 700),
            }
        )
    return out or [dict(item) for item in DEFAULT_CATEGORIES]


def _resample(samples: array, rate: int, target: int) -> array:
    """Bring a mono 16-bit chunk to the story sample rate."""
    if not samples or rate == target:
        return samples
    try:
        import audioop  # type: ignore

        converted, _ = audioop.ratecv(samples.tobytes(), 2, 1, rate, target, None)
        return array("h", converted)
    except Exception:
        pass
    ratio = rate / float(target)
    size = max(1, int(len(samples) / ratio))
    out = array("h", bytes(2 * size))
    for i in range(size):
        out[i] = samples[min(len(samples) - 1, int(i * ratio))]
    return out


class StoryService:
    """Runs the agent pipeline in a thread and stores the finished stories."""

    def __init__(
        self,
        stories_dir: Path,
        ai: Any,
        categories_path: Optional[Path] = None,
        tts: Any = None,
    ) -> None:
        self.dir = Path(stories_dir)
        self.ai = ai
        self.tts = tts
        self.categories_path = Path(categories_path) if categories_path else None
        self._lock = threading.Lock()
        self._state: Dict[str, Any] = self._empty_state()
        self._audio: Dict[str, Any] = self._empty_audio()
        self._categories = self._load_categories()
        self._test_lock = threading.Lock()
        self._test_results: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def _empty_state() -> Dict[str, Any]:
        return {
            "running": False,
            "step": "",
            "label": "",
            "percent": 0,
            "started": 0.0,
            "retries": 0,
            "story_id": None,
            "error": None,
            "orchestrator": "",
            "writer": "",
            "log": [],
        }

    @staticmethod
    def _empty_audio() -> Dict[str, Any]:
        return {
            "running": False,
            "story_id": None,
            "percent": 0,
            "label": "",
            "line": 0,
            "lines": 0,
            "url": None,
            "seconds": 0.0,
            "error": None,
            "updated": 0.0,
        }

    # ----------------------------------------------------------------- status
    def status(self) -> Dict[str, Any]:
        with self._lock:
            state = {**self._state, "log": list(self._state["log"])}
        installed = self.installed_models()
        with self._lock:
            state["audio"] = dict(self._audio)
        state["categories"] = self.categories()
        state["templates"] = self.templates()
        state["dir"] = str(self.dir)
        state["count"] = len(self.list())
        state["models"] = installed
        state["model"] = self.default_writer(installed)
        state["writer"] = self.default_writer(installed)
        state["orchestrator"] = self.default_orchestrator(installed)
        return state

    # ------------------------------------------------------------- categories
    def _load_categories(self) -> Dict[str, Dict[str, str]]:
        raw: Any = None
        if self.categories_path and self.categories_path.exists():
            try:
                raw = json.loads(self.categories_path.read_text(encoding="utf-8"))
            except Exception:
                raw = None
        return {
            item["id"]: {
                "label": item["label"],
                "brief": item["brief"],
                "prompt": item["prompt"],
            }
            for item in _normalize_categories(raw)
        }

    def categories(self) -> List[Dict[str, str]]:
        return [{"id": key, **meta} for key, meta in self._categories.items()]

    def category(self, key: str) -> Dict[str, str]:
        meta = self._categories.get(key) or next(iter(self._categories.values()))
        return {"id": key, **meta}

    def save_categories(self, raw: Any) -> List[Dict[str, str]]:
        items = _normalize_categories(raw)
        self._categories = {
            item["id"]: {
                "label": item["label"],
                "brief": item["brief"],
                "prompt": item["prompt"],
            }
            for item in items
        }
        if self.categories_path:
            self.categories_path.parent.mkdir(parents=True, exist_ok=True)
            self.categories_path.write_text(
                json.dumps(self.categories(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return self.categories()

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
        }
        return sorted(name for name in names if name)

    def ai_provider(self) -> str:
        settings = getattr(self.ai, "settings", None) or {}
        return str(settings.get("provider") or "local").strip().lower()

    def pick_model(
        self,
        wanted: Any,
        models: Optional[List[str]] = None,
        fallback: str = "",
    ) -> str:
        """Model for the provider in Ajustes; the tab value only wins if it matches."""
        names = self.installed_models() if models is None else models
        return pick_provider_model(self.ai_provider(), wanted, names, fallback)

    def default_model(self, installed: Optional[List[str]] = None) -> str:
        models = self.installed_models() if installed is None else installed
        # El proveedor de Ajustes manda también acá: no se elige de nuevo.
        if self.ai_provider() != "local":
            return pick_provider_model(self.ai_provider(), "", models)
        for wanted in FAST_MODELS:
            base = wanted.split(":", 1)[0]
            for name in models:
                if name == wanted or name.startswith(wanted + ":") or name.split(":", 1)[0] == base:
                    return name
        if models:
            return models[0]
        settings = getattr(self.ai, "settings", None) or {}
        return str(settings.get("model") or "")

    def default_orchestrator(self, installed: Optional[List[str]] = None) -> str:
        """DeepSeek-R1 planifica; si no está, Nemotron o cualquier variante."""
        models = self.installed_models() if installed is None else installed
        if self.ai_provider() != "local":
            return pick_provider_model(self.ai_provider(), "", models)
        for wanted in (DEFAULT_ORCHESTRATOR,) + PLANNER_HINTS:
            for name in models:
                if name.lower() == wanted.lower():
                    return name
        for hint in PLANNER_HINTS:
            for name in models:
                if hint in name.split(":", 1)[0].lower():
                    return name
        return self.default_model(models)

    def default_writer(self, installed: Optional[List[str]] = None) -> str:
        """Un modelo narrativo para el guion, más capaz que el de planificar.

        Nunca elige uno diminuto ni uno de más de 40B por parecerse de nombre:
        «llama3:8b» no debe caer en «llama3:70b».
        """
        models = self.installed_models() if installed is None else installed
        if self.ai_provider() != "local":
            return pick_provider_model(self.ai_provider(), "", models)
        for wanted in WRITER_MODELS:
            for name in models:
                if name.lower() == wanted.lower():
                    return name
        for wanted in WRITER_MODELS:
            base = wanted.split(":", 1)[0].lower()
            for name in models:
                if name.split(":", 1)[0].lower() != base:
                    continue
                size = _model_billions(name)
                if _unusable_model(name) or (size and size > 40):
                    continue
                return name
        capable = [name for name in models if not _unusable_model(name)]
        if capable:
            return sorted(capable, key=str.lower)[0]
        return self.default_model(models)

    def templates(self) -> List[Dict[str, Any]]:
        """Historias de ejemplo, listas para ejecutar y comparar salidas."""
        out: List[Dict[str, Any]] = []
        for item in STORY_TEMPLATES:
            row = {
                key: item[key]
                for key in (
                    "id",
                    "label",
                    "category",
                    "minutes",
                    "idea",
                    "description",
                    "elements",
                    "prompt",
                )
            }
            row["category_label"] = (
                self._categories[item["category"]]["label"]
                if item["category"] in self._categories
                else ""
            )
            out.append(row)
        return out

    def _log(
        self,
        agent: str,
        text: str,
        percent: Optional[int] = None,
        model: str = "",
    ) -> None:
        with self._lock:
            entry = {"at": time.time(), "agent": agent, "text": text, "model": model}
            log = (self._state["log"] + [entry])[-MAX_LOG:]
            self._state["log"] = log
            self._state["step"] = agent
            self._state["label"] = text
            if percent is not None:
                self._state["percent"] = max(0, min(99, int(percent)))

    # --------------------------------------------------------------- requests
    def _request(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        idea = _text(payload.get("idea"), 1200)
        description = _text(payload.get("description"), 1200)
        prompt = _text(payload.get("prompt"), 1200)
        elements = _text(payload.get("elements") or payload.get("elementos"), 1200)
        if not description and not prompt and not idea and not elements:
            raise ValueError("Escribí una descripción o un prompt inicial.")
        category = str(payload.get("category") or "").strip().lower()
        if category not in self._categories:
            raise ValueError("Categoría desconocida.")
        participants = _participants(payload.get("participants"))
        if not participants:
            raise ValueError("Agregá al menos un participante con su voz.")
        if not any(item["role"] == "narrador" for item in participants):
            participants[0]["role"] = "narrador"
        try:
            scenes_raw = payload.get("scenes")
            if scenes_raw is None or scenes_raw == "":
                scenes = _scenes_for(_minutes(payload.get("minutes")))
            else:
                scenes = int(scenes_raw)
        except (TypeError, ValueError):
            scenes = _scenes_for(_minutes(payload.get("minutes")))
        minutes = _minutes(payload.get("minutes"))
        return {
            "idea": idea or description or prompt or elements,
            "title": _text(payload.get("title"), 120),
            "description": description,
            "prompt": prompt,
            "elements": elements,
            "category": category,
            "minutes": minutes,
            "target_words": _words_for(minutes),
            "participants": participants,
            "scenes": max(1, min(MAX_SCENES, scenes)),
            # Orquestador y redactor viajan por separado: cada uno con su modelo.
            "orchestrator": self.pick_model(
                payload.get("orchestrator"), fallback=self.default_orchestrator()
            ),
            "model": self.pick_model(payload.get("model"), fallback=self.default_writer()),
        }

    def start(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        request = self._request(payload)
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Ya hay una historia generándose. Esperá a que termine.")
            if self._test_lock.locked():
                raise RuntimeError("Hay un test corriendo. Esperá a que termine.")
            self._state = {**self._empty_state(), "running": True, "started": time.time()}
        threading.Thread(target=self._run, args=(request,), daemon=True).start()
        return self.status()

    def _ask(self, agent: str, what: str, call, model: str = ""):
        """Run one agent, retrying instead of ending the whole story."""
        for attempt in range(1, AGENT_ATTEMPTS + 1):
            try:
                return call()
            except Exception as exc:
                if attempt >= AGENT_ATTEMPTS:
                    raise
                with self._lock:
                    self._state["retries"] = int(self._state.get("retries") or 0) + 1
                self._log(
                    agent,
                    f"{what} Reintento {attempt + 1}/{AGENT_ATTEMPTS}: {_text(exc, 160)}",
                    model=model,
                )
                time.sleep(1.0)

    # ------------------------------------------------------------------- plan
    def _cast_for(self, characters: List[Dict[str, str]]) -> List[Dict[str, str]]:
        """Narrador + personajes del plan, voces Supertonic por género."""
        voices = [voice for voice in TTS_VOICES.get("supertonic") or [] if voice]
        if not voices:
            voices = ["F1"]
        female = [voice for voice in voices if str(voice).upper().startswith("F")]
        male = [voice for voice in voices if str(voice).upper().startswith("M")]
        if not female:
            female = voices
        if not male:
            male = voices
        used_f = 0
        used_m = 0
        used_voices = set()
        cast = [
            {
                "name": "Narrador",
                "voice": female[0] if female else voices[0],
                "role": "narrador",
                "personality": "Cuenta la historia: marca el ritmo y la tensión.",
                "description": "Cuenta la historia: marca el ritmo y la tensión.",
                "gender": "femenino",
            }
        ]
        used_voices.add(cast[0]["voice"])
        for item in characters:
            if len(cast) >= MAX_PARTICIPANTS:
                break
            if is_narrator_name(item.get("nombre")):
                continue
            gender_raw = str(item.get("genero") or item.get("gender") or "").strip().lower()
            if gender_raw.startswith("f") or gender_raw in ("femenino", "female", "mujer"):
                gender = "femenino"
            elif gender_raw.startswith("m") or gender_raw in ("masculino", "male", "hombre"):
                gender = "masculino"
            else:
                # Sin género explícito: alternar para no repetir la misma voz.
                gender = "femenino" if used_f <= used_m else "masculino"
            pool = female if gender == "femenino" else male
            voice = None
            for candidate in pool:
                if candidate not in used_voices:
                    voice = candidate
                    break
            if voice is None:
                idx = used_f if gender == "femenino" else used_m
                voice = pool[idx % len(pool)]
            used_voices.add(voice)
            if gender == "femenino":
                used_f += 1
            else:
                used_m += 1
            personality = _text(item.get("personalidad") or item.get("personality"), 220)
            cast.append(
                {
                    "name": item["nombre"],
                    "voice": voice,
                    "role": "personaje",
                    "personality": personality,
                    "description": personality,
                    "gender": gender,
                }
            )
        return cast

    def _merge_cast(
        self,
        participants: List[Dict[str, str]],
        characters: List[Dict[str, str]],
    ) -> List[Dict[str, str]]:
        """Narrador + personajes del plan; el reparto del autor manda.

        Un plan que agrega personajes necesita sus voces: si el autor sólo cargó
        al narrador, el reparto se completa acá y nunca pasa de 3 personajes.
        """
        narrator: Optional[Dict[str, str]] = None
        cast: List[Dict[str, str]] = []
        for item in participants:
            if item.get("role") == "narrador" and narrator is None:
                narrator = dict(item)
            else:
                cast.append(dict(item))
        if narrator is None and participants:
            narrator = dict(participants[0])
            narrator["role"] = "narrador"
            cast = cast[1:]
        cast = cast[:MAX_SPEAKING_CHARACTERS]
        used = {str(item.get("name") or "").lower() for item in cast}
        pending = [
            item
            for item in characters
            if str(item.get("nombre") or "").lower() not in used
            and not is_narrator_name(item.get("nombre"))
        ]
        room = MAX_SPEAKING_CHARACTERS - len(cast)
        if pending and room > 0:
            built = self._cast_for(pending)
            cast.extend(built[1 : 1 + room])
        return ([narrator] if narrator else []) + cast

    def _plan_draft(
        self,
        idea: str,
        category: str,
        minutes: float,
        base: str,
        model: str,
        elements: str = "",
        strict: bool = False,
    ) -> Dict[str, Any]:
        """El orquestador convierte una idea suelta en el plan de la historia."""
        meta = self.category(category)
        scenes_wanted = _scenes_for(minutes)
        words = _words_for(minutes)
        system = (
            "Sos el orquestador de un canal de historias narradas en español "
            "rioplatense. Convertís una idea y una duración en un plan de producción "
            "listo para escribir. Devolvés únicamente el JSON pedido, sin "
            "explicaciones ni markdown.\n"
            f"Categoría: {meta['label']}. {meta['brief']} {meta['prompt']}\n"
            f"{NARRATIVE_CONTRACT}\n{CHARACTER_RULES}"
        )
        user = (
            f"Idea del autor: {idea}\n"
            + (f"Elementos principales (respetalos): {elements}\n" if elements else "")
            + f"Categoría elegida: {meta['label']} (no la cambies).\n"
            f"Duración objetivo: {minutes:g} minutos de narración, alrededor de "
            f"{words} palabras repartidas en {scenes_wanted} escenas de "
            f"~{round(words / scenes_wanted)} palabras cada una.\n\n"
            "Armá el plan completo. El título tiene que ser corto y con gancho; la "
            "descripción resume la historia en dos o tres frases; el prompt inicial "
            "explica cómo contarla (voz, tono, punto de vista y giro final). Los "
            "elementos principales describen el mundo y los hechos base (escenario, "
            "hora, objeto clave, etc.) en una o dos frases.\n"
            "La historia tiene que ser una sola: la escena 1 presenta el gancho, las "
            "del medio escalan con un hecho nuevo cada una y la última resuelve el "
            "giro y deja una consecuencia. Ninguna escena repite la situación "
            "anterior ni sirve sólo para describir un clima.\n"
            f"Devolvé exactamente {scenes_wanted} escenas, numeradas desde 1 y con un "
            "objetivo concreto cada una; cada escena tiene que cerrar con un hecho "
            "concreto (un objeto que cambia de lugar, una decisión o una revelación).\n"
            + (
                "Es obligatorio: el arreglo 'escenas' tiene que traer "
                f"{scenes_wanted} objetos, ni uno menos.\n"
                if strict
                else ""
            )
            + "Hasta 3 personajes con nombres propios distintos, sólo si tienen que "
            "hablar, con su género (femenino/masculino) y una descripción corta. "
            "No incluyas al narrador en 'personajes'.\n"
            "No copies los valores de ejemplo como «string»: escribí el contenido "
            "real del plan.\n"
            "Devolvé JSON con esta forma exacta, con una entrada por escena:\n"
            '{"titulo": "string", "descripcion": "string", "elementos": "string", '
            '"prompt_inicial": "string", "premisa": "string", '
            '"personajes": [{"nombre": "string", "genero": "femenino|masculino", "rol": "protagonista|antagonista|secundario", "personalidad": "string"}], '
            f'"escenas": [{_scene_skeleton(scenes_wanted)}]}}'
        )
        # Un plan largo trae muchas escenas: el presupuesto de tokens crece con ellas.
        data = chat_json(
            base,
            model,
            system,
            user,
            max_tokens=min(4000, 500 + scenes_wanted * 45),
            temperature=0.85,
        )
        characters = _plan_characters(data.get("personajes"))
        scenes_out: List[Dict[str, Any]] = []
        raw_scenes = [item for item in (data.get("escenas") or []) if isinstance(item, dict)]
        # La duración manda: nunca más escenas que las que pide.
        for index, item in enumerate(raw_scenes[:scenes_wanted], start=1):
            scenes_out.append(
                {
                    "numero": index,
                    "titulo": _text(item.get("titulo") or item.get("title"), 160)
                    or f"Escena {index}",
                    "objetivo": _text(item.get("objetivo") or item.get("goal"), 400),
                }
            )
        if not scenes_out:
            raise RuntimeError("El orquestador no devolvió escenas para la historia.")
        title = _text(data.get("titulo") or data.get("title"), 120)
        premise = _text(data.get("premisa") or data.get("premise"), 800)
        if (title and _placeholder(title)) or _placeholder(premise):
            raise RuntimeError(
                "El orquestador copió el ejemplo («string») en vez de escribir el plan."
            )
        if any(_placeholder(item["objetivo"]) for item in scenes_out):
            raise RuntimeError("El orquestador devolvió una escena sin objetivo concreto.")
        return {
            "title": title or _text(idea, 80),
            "description": _text(data.get("descripcion") or data.get("description"), 900),
            "elements": _text(data.get("elementos") or data.get("elements"), 900) or elements,
            "prompt": _text(data.get("prompt_inicial") or data.get("prompt"), 900),
            "premise": _text(data.get("premisa") or data.get("premise"), 800),
            "characters": characters,
            "scenes": scenes_out,
        }

    def _plan_with_retries(
        self,
        idea: str,
        category: str,
        minutes: float,
        base: str,
        model: str,
        steps: List[Dict[str, Any]],
        started: float,
        elements: str = "",
        attempts: int = 2,
    ) -> Dict[str, Any]:
        """Un plan corto no sirve: se pide de nuevo hasta tener las escenas."""
        scenes_wanted = _scenes_for(minutes)
        error = ""
        for attempt in range(1, attempts + 1):
            try:
                draft = self._plan_draft(
                    idea, category, minutes, base, model, elements=elements,
                    strict=attempt > 1,
                )
            except Exception as exc:
                draft = None
                error = _text(exc, 240)
            else:
                error = ""
                if len(draft["scenes"]) >= scenes_wanted:
                    return draft
                error = (
                    f"Devolvió {len(draft['scenes'])} de {scenes_wanted} escenas "
                    "que pide la duración"
                )
            if attempt < attempts:
                steps.append(
                    {
                        "agent": "orquestador",
                        "model": model,
                        "text": f"{error}; se pide de nuevo…",
                        "ms": int((time.time() - started) * 1000),
                    }
                )
                time.sleep(1.0)
        raise RuntimeError(f"El orquestador no pudo planificar: {error}")

    def plan(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Rellena el panel de nueva historia a partir de una idea y minutos.

        Devuelve el borrador completo (título, descripción, prompt inicial,
        escenas y participantes) sin escribir todavía la historia: el autor lo
        revisa, lo edita y recién ahí genera.
        """
        idea = _text(payload.get("idea") or payload.get("prompt"), 1200)
        elements = _text(payload.get("elements") or payload.get("elementos"), 1200)
        if not idea and not elements:
            raise ValueError("Escribí la idea de la historia.")
        category = str(payload.get("category") or "").strip().lower()
        if category not in self._categories:
            raise ValueError("Categoría desconocida.")
        minutes = _minutes(payload.get("minutes"))
        installed = self.installed_models()
        model = self.pick_model(
            payload.get("orchestrator"), installed, self.default_orchestrator(installed)
        )
        if not model:
            raise RuntimeError("Elegí un modelo orquestador para planificar la historia.")
        base = self.base_url()
        started = time.time()
        steps: List[Dict[str, Any]] = [
            {
                "agent": "orquestador",
                "model": model,
                "text": f"Planificando para {minutes:g} minutos: {_text(idea, 90)}",
                "ms": 0,
            }
        ]
        draft = self._plan_with_retries(
            idea, category, minutes, base, model, steps, started, elements=elements
        )
        cast = self._cast_for(draft["characters"])
        steps.append(
            {
                "agent": "orquestador",
                "model": model,
                "text": (
                    f"«{draft['title']}»: {len(draft['scenes'])} escenas y "
                    f"{len(cast)} voces."
                ),
                "ms": int((time.time() - started) * 1000),
            }
        )
        return {
            "ok": True,
            "idea": idea,
            "title": draft["title"],
            "description": draft["description"] or draft["premise"],
            "elements": draft.get("elements") or elements,
            "prompt": draft["prompt"],
            "premise": draft["premise"],
            "category": category,
            "category_label": self.category(category)["label"],
            "minutes": minutes,
            "target_words": _words_for(minutes),
            "scenes": len(draft["scenes"]),
            "scene_plan": draft["scenes"],
            "characters": draft["characters"],
            "participants": cast,
            "model": model,
            "seconds": round(time.time() - started, 1),
            "steps": steps,
        }

    # --------------------------------------------------------------- pipeline
    def _outline(
        self,
        request: Dict[str, Any],
        base: str,
        model: str,
        strict: bool = False,
    ) -> Dict[str, Any]:
        category = self.category(request["category"])
        system = (
            "Sos el arquitecto de historias de un canal de narración en español. "
            "Devolvés únicamente el JSON pedido, sin explicaciones ni markdown.\n"
            f"Categoría: {category['label']}. {category['brief']} {category['prompt']}\n"
            f"{NARRATIVE_CONTRACT}\n{CHARACTER_RULES}"
        )
        user = (
            f"Descripción del autor: {request['description'] or '(sin descripción)'}\n"
            f"Elementos principales: {request.get('elements') or '(sin elementos)'}\n"
            f"Prompt inicial: {request['prompt'] or '(sin prompt)'}\n\n"
            "Participantes disponibles (usá estos nombres exactos):\n"
            f"{_cast_block(request['participants'])}\n\n"
            f"Devolvé exactamente {request['scenes']} escenas, numeradas desde 1.\n"
            + (
                "Es obligatorio: el arreglo 'escenas' tiene que traer "
                f"{request['scenes']} objetos, ni uno menos.\n"
                if strict
                else ""
            )
            + "\n"
            "Armá el esqueleto de la historia. Sólo los participantes con rol "
            "'personaje' pueden ser personajes de la trama; el narrador no es un "
            "personaje. Cada objetivo describe un hecho concreto que cambia la "
            "situación, no una atmósfera. Los objetivos tienen que encadenarse: la "
            "escena 1 presenta el gancho, las del medio escalan y la última "
            "resuelve el giro.\n"
            "No copies los valores de ejemplo como «string»: escribí el contenido "
            "real de la historia.\n"
            "Devolvé JSON con esta forma exacta:\n"
            '{"titulo": "string", "premisa": "string", '
            '"personajes": [{"nombre": "string", "genero": "femenino|masculino", "rol": "protagonista|antagonista|secundario", "descripcion": "string"}], '
                        '"escenas": [' + _scene_skeleton(request["scenes"]) + ']}'
        )
        data = chat_json(
            base,
            model,
            system,
            user,
            max_tokens=min(4000, 500 + request["scenes"] * 45),
            temperature=0.85,
        )
        scenes = [item for item in (data.get("escenas") or []) if isinstance(item, dict)]
        if not scenes:
            raise RuntimeError("El arquitecto no devolvió escenas.")
        title = _text(data.get("titulo"), 120)
        premise = _text(data.get("premisa"), 800)
        scenes_out = [
            {
                "numero": index,
                "titulo": _text(item.get("titulo") or item.get("title"), 160)
                or f"Escena {index}",
                "objetivo": _text(item.get("objetivo") or item.get("goal"), 400),
            }
            for index, item in enumerate(scenes[: request["scenes"]], start=1)
        ]
        if _placeholder(title) or _placeholder(premise):
            raise RuntimeError(
                "El arquitecto copió el ejemplo («string») en vez de escribir la historia."
            )
        if any(_placeholder(item["objetivo"]) for item in scenes_out):
            raise RuntimeError("El arquitecto devolvió una escena sin objetivo concreto.")
        characters = _plan_characters(data.get("personajes"))
        return {
            "titulo": title,
            "premisa": premise,
            "personajes": characters,
            "escenas": scenes_out,
        }

    def _scene_lines(
        self,
        request: Dict[str, Any],
        outline: Dict[str, Any],
        scene: Dict[str, Any],
        base: str,
        model: str,
        problems: Optional[List[str]] = None,
        previous: Optional[Dict[str, Any]] = None,
        state: Optional[List[Dict[str, Any]]] = None,
        next_goal: str = "",
        last: bool = False,
    ) -> Dict[str, Any]:
        category = self.category(request["category"])
        system = (
            "Sos el guionista de un canal de narración en español rioplatense. "
            "Escribís prosa para ser leída en voz alta y devolvés sólo el JSON pedido.\n"
            f"Categoría: {category['label']}. {category['brief']} {category['prompt']}\n"
            f"{NARRATIVE_CONTRACT}\n{CHARACTER_RULES}"
        )
        # Cuántas palabras tiene que tener esta escena para respetar los minutos.
        # Los modelos suelen quedarse ~6% cortos, así que se pide un poco de más.
        per_scene = max(
            90, round(1.1 * request["target_words"] / max(1, request["scenes"]))
        )
        revision = ""
        if problems:
            revision = (
                "\nLa versión anterior tenía estos problemas; corregilos:\n"
                + "\n".join(f"- {item}" for item in problems[:8])
                + "\nAplicá cada problema uno por uno: la versión nueva tiene que "
                "resolverlos todos, sin acortar la escena ni cambiar la voz de los "
                "personajes.\n"
            )
            if previous and previous.get("lines"):
                revision += (
                    "\nVersión anterior de la escena:\n"
                    + json.dumps(previous.get("lines"), ensure_ascii=False)[:2000]
                    + "\n"
                )
        closing = (
            "\nCerrá la escena con un hecho concreto y visible: un objeto que cambia "
            "de lugar, una decisión que se toma o una revelación. No cierres con una "
            "reflexión, una pregunta retórica ni una imagen poética.\n"
        )
        if next_goal:
            closing += (
                "La escena siguiente arranca desde ese hecho; su objetivo es: "
                f"{_text(next_goal, 300)}\n"
            )
        elif last:
            closing += (
                "Es la última escena: ese hecho final tiene que cerrar la premisa.\n"
            )
        # El largo de los bloques se ajusta a la duración pedida: una escena corta
        # no puede llevar 8 bloques de 900 caracteres. Las escenas largas (~2 min)
        # mantienen el formato de siempre para no romper su coherencia.
        if per_scene >= WORDS_PER_SCENE:
            blocks_low, blocks_high = 8, 12
            chars_low, chars_high = 300, 900
            block_words = ""
        else:
            blocks_high = max(2, min(7, round(per_scene / 55)))
            blocks_low = max(2, blocks_high - 1)
            chars_high = max(180, min(400, round(per_scene * 7 / blocks_high)))
            chars_low = max(110, round(chars_high * 0.7))
            words_high = max(12, round(per_scene / blocks_high))
            words_low = max(8, round(words_high * 0.75))
            block_words = f" (unas {words_low} a {words_high} palabras)"
        user = (
                        f"Historia: {outline['titulo']}\nPremisa: {outline['premisa']}\n"
            f"Elementos principales: {request.get('elements') or '(sin elementos)'}\n\n"
            f"Personajes: {json.dumps(outline['personajes'], ensure_ascii=False)[:1200]}\n\n"
            f"{_state_block(state)}"
            f"Escena {scene.get('numero', 1)}: {_text(scene.get('titulo'), 160)}. "
            f"Objetivo: {_text(scene.get('objetivo'), 300)}\n\n"
            "Voces (usá estos nombres exactos; sólo estos nombres pueden hablar y "
            "no agregues otros; el narrador cuenta y no es un personaje):\n"
            f"{_voice_block(request['participants'])}\n"
            f"{revision}"
            f"{closing}\n"
            f"Devolvé entre {blocks_low} y {blocks_high} bloques alternando narrador y "
            f"personajes; NUNCA menos de {blocks_low}. La escena entera tiene que "
            f"rondar las {per_scene} palabras. Cada bloque es una intervención de 2 a "
            f"4 frases y entre {chars_low} y {chars_high} caracteres{block_words}, en "
            "prosa continua: "
            "nada de acotaciones técnicas ni encabezados. El narrador encadena varias "
            "frases seguidas y cuenta lo que pasa; cada personaje dice en voz alta, en "
            "primera persona, lo que piensa o decide, no una frase suelta y nunca "
            "narra la escena. Si un personaje no tiene nada que decir, no lo hagas "
            "hablar.\n"
            'Devolvé JSON: {"numero": 1, "lineas": [{"participante": "string", "texto": "string"}]}'

        )
        data = chat_json(base, model, system, user, max_tokens=2600, temperature=0.8)
        lines = _script_lines(data)
        # Una escena corta se queda corta en minutos: se pide ampliar una vez.
        minimum = max(120, round(per_scene * 0.8))
        words = sum(len(item["text"].split()) for item in lines)
        if lines and not problems and words < minimum:
            try:
                more = chat_json(
                    base,
                    model,
                    system,
                    f"{user}\nLa escena quedó en {words} palabras y el objetivo son "
                    f"{per_scene}. Ampliala con detalles concretos y más intercambio "
                    "entre los personajes, manteniendo el mismo cierre. Devolvé la "
                    "escena completa, no sólo lo que falta.\n",
                    max_tokens=2600,
                    temperature=0.8,
                )
            except Exception:
                more = {}
            expanded = _script_lines(more)
            if sum(len(item["text"].split()) for item in expanded) > words:
                lines = expanded
        # Una escena corta también puede pasarse de largo: se pide recortar una vez.
        # Las escenas largas conservan su formato para no tocar su coherencia.
        maximum = max(minimum + 40, round(per_scene * 1.2))
        words = sum(len(item["text"].split()) for item in lines)
        if lines and per_scene < WORDS_PER_SCENE and words > maximum:
            try:
                shorter = chat_json(
                    base,
                    model,
                    system,
                    f"{user}\nLa escena quedó en {words} palabras y el objetivo son "
                    f"{per_scene}. Recortala a unas {per_scene} palabras: quitá "
                    "adornos y repeticiones, mantené los hechos y el mismo cierre, y "
                    "devolvé la escena completa.\n",
                    max_tokens=2600,
                    temperature=0.8,
                )
            except Exception:
                shorter = {}
            trimmed = _script_lines(shorter)
            if trimmed and sum(len(item["text"].split()) for item in trimmed) < words:
                lines = trimmed
        lines = _bind_lines(lines, request["participants"])
        if not lines:
            # Una corrección vacía no debe tirar abajo la escena que ya estaba bien.
            if previous and previous.get("lines"):
                return {**previous, "revised": False}
            raise RuntimeError(
                f"El guionista no escribió la escena {scene.get('numero', 1)} "
                f"(devolvió {json.dumps(data, ensure_ascii=False)[:180]})."
            )
        return {
            "number": int(scene.get("numero") or 0),
            "title": _text(scene.get("titulo"), 160),
            "lines": lines,
            "revised": True,
        }

    def _scene_summary(
        self,
        outline: Dict[str, Any],
        scene: Dict[str, Any],
        base: str,
        model: str,
    ) -> str:
        """Una frase con el cambio concreto que deja la escena.

        Es el estado acumulado que reciben las escenas siguientes: sin esto el
        guionista repite la misma situación escena tras escena.
        """
        system = (
            "Sos el continuista de un canal de narrativa. Leés una escena y "
            "devolvés sólo el JSON pedido, sin explicaciones."
        )
        lines = "\n".join(
            f"{line['participant']}: {line['text']}" for line in scene["lines"]
        )[:3000]
        user = (
            f"Premisa: {outline['premisa']}\n"
            f"Escena {scene['number']} «{scene['title']}»:\n{lines}\n\n"
            "Resumí en una sola frase de hasta 30 palabras el hecho concreto que "
            "deja esta escena: qué cambió, quién lo hizo y qué quedó pendiente. "
            "Sin imágenes poéticas ni opiniones.\n"
            'Devolvé JSON: {"resumen": "string"}'
        )
        data = chat_json(base, model, system, user, max_tokens=180, temperature=0.2)
        return _text(data.get("resumen") or data.get("summary"), 300)

    def _review(
        self,
        kind: str,
        request: Dict[str, Any],
        outline: Dict[str, Any],
        scene: Dict[str, Any],
        base: str,
        model: str,
        state: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if kind == "narrativa":
            system = (
                "Sos el editor de continuidad de un canal de narrativa. Revisás una "
                "escena contra la premisa y devolvés sólo el JSON pedido."
            )
            focus = (
                "Buscá incoherencias con la premisa, cabos sueltos, cambios de "
                "escenario sin transición, repeticiones y un final de escena que no "
                "empuje la historia. Verificá además que la escena cierre con un "
                "hecho concreto (un objeto que cambia de lugar, una decisión o una "
                "revelación) y que no repita algo que ya pasó antes. Marcá como "
                "problema una escena que sólo describe atmósfera, a un hablante que "
                "no esté en Participantes y al narrador contando en estilo indirecto "
                "lo que dijo un personaje."
            )
        else:
            system = (
                "Sos el validador de personajes de un canal de narrativa. Revisás una "
                "escena y devolvés sólo el JSON pedido."
            )
            focus = (
                "Buscá líneas que no correspondan a la voz, la personalidad o el rol "
                "del personaje que habla, cambios de registro y personajes que saben "
                "cosas que todavía no pueden saber."
            )
        cast = ", ".join(item["name"] for item in request["participants"])
        user = (
            f"Premisa: {outline['premisa']}\n"
            f"{_state_block(state)}"
            f"Personajes: {json.dumps(outline['personajes'], ensure_ascii=False)[:1200]}\n"
            f"Participantes: {cast}\n\n"
            f"Escena {scene['number']} «{scene['title']}»:\n"
            + "\n".join(f"{line['participant']}: {line['text']}" for line in scene["lines"])[:3500]
            + f"\n\n{focus}\n"
            'Devolvé JSON: {"ok": true, "problemas": []} si no hay problemas, o '
            '{"ok": false, "problemas": ["el problema, en una frase concreta"]}. '
            "Cada problema es una frase real en español, no un ejemplo de forma."
        )
        data = chat_json(base, model, system, user, max_tokens=350, temperature=0.2)
        problems = []
        for item in data.get("problemas") or []:
            text = _text(item, 400)
            # Los modelos chicos devuelven el ejemplo de la forma («string»).
            if len(text) < 12 or text.lower().strip(".:;" + '"') in (
                "string",
                "problema",
                "problemas",
                "texto",
                "ejemplo",
                "aqui va el problema",
                "aquí va el problema",
            ):
                continue
            problems.append(text)
        return {
            "ok": bool(data.get("ok", not problems)) and not problems,
            "problems": problems[:8],
        }

    def _review_safe(
        self,
        kind: str,
        request: Dict[str, Any],
        outline: Dict[str, Any],
        scene: Dict[str, Any],
        base: str,
        model: str,
        state: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """A failed review keeps the scene; it must not end the story."""
        agent = "critico" if kind == "narrativa" else "personajes"
        try:
            return self._ask(
                agent,
                f"La revisión de {kind} no respondió bien.",
                lambda: self._review(
                    kind, request, outline, scene, base, model, state=state
                ),
            )
        except Exception as exc:
            self._log(agent, f"Se salteó la revisión de {kind}: {_text(exc, 160)}")
            return {"ok": True, "problems": []}

    def _run(self, request: Dict[str, Any]) -> None:
        started = time.time()
        base = self.base_url()
        installed = self.installed_models()
        orchestrator = request["orchestrator"] or self.default_orchestrator(installed)
        writer = request["model"] or self.default_writer(installed)
        story_id = None
        try:
            if not writer:
                raise RuntimeError("Elegí un modelo redactor de Ollama para generar la historia.")
            orchestrator = orchestrator or writer
            with self._lock:
                self._state["orchestrator"] = orchestrator
                self._state["writer"] = writer
            total = max(1, 1 + request["scenes"] * 5)
            done = 0

            def bump(agent: str, text: str, model: str = "") -> None:
                nonlocal done
                done += 1
                self._log(agent, text, int(done * 95 / total), model=model)

            self._log(
                "arquitecto",
                f"Armando premisa, personajes y escenas con {orchestrator}…",
                2,
                model=orchestrator,
            )
            outline = self._ask(
                "arquitecto",
                "El arquitecto no pudo cerrar el esqueleto.",
                lambda: self._outline(request, base, orchestrator),
                model=orchestrator,
            )
            if len(outline["escenas"]) < request["scenes"]:
                self._log(
                    "arquitecto",
                    f"Devolvió {len(outline['escenas'])} de {request['scenes']} escenas; se pide de nuevo…",
                    model=orchestrator,
                )
                try:
                    retry = self._ask(
                        "arquitecto",
                        "El arquitecto no completó las escenas que faltaban.",
                        lambda: self._outline(request, base, orchestrator, strict=True),
                        model=orchestrator,
                    )
                except Exception:
                    retry = None
                if retry and len(retry["escenas"]) > len(outline["escenas"]):
                    outline = retry
                self._log(
                    "arquitecto",
                    f"Quedaron {len(outline['escenas'])} escenas.",
                    model=orchestrator,
                )
            # El plan puede sumar personajes: sin esto hablaban todos con la voz
            # del narrador y aparecían hablantes fuera del reparto.
            outline["personajes"] = _plan_characters(outline.get("personajes"))
            merged = self._merge_cast(request["participants"], outline["personajes"])
            if len(merged) > len(request["participants"]):
                request = {**request, "participants": merged}
                self._log(
                    "arquitecto",
                    f"Voces de la historia: {len(merged)} (narrador + "
                    f"{len(merged) - 1} personajes).",
                    model=orchestrator,
                )
            title = request["title"] or outline["titulo"] or "Historia sin título"
            bump(
                "arquitecto",
                f"Esqueleto listo: {len(outline['escenas'])} escenas.",
                orchestrator,
            )

            scenes: List[Dict[str, Any]] = []
            total_scenes = len(outline["escenas"])
            # Estado acumulado: lo que cada escena dejó, para que la siguiente
            # avance en vez de repetir la situación.
            state: List[Dict[str, Any]] = []
            for index, raw_scene in enumerate(outline["escenas"], start=1):
                scene_ref = dict(raw_scene)
                scene_ref.setdefault("numero", index)
                scene_title = _text(scene_ref.get("titulo"), 80) or f"escena {index}"
                next_goal = (
                    _text(outline["escenas"][index].get("objetivo"), 300)
                    if index < total_scenes
                    else ""
                )
                self._log(
                    "guionista",
                    f"Escribiendo la escena {index} de {total_scenes} ({scene_title})…",
                    model=writer,
                )
                try:
                    scene = self._ask(
                        "guionista",
                        f"El guionista no cerró la escena {index}.",
                        lambda: self._scene_lines(
                            request, outline, scene_ref, base, writer,
                            state=state, next_goal=next_goal,
                            last=index >= total_scenes,
                        ),
                        model=writer,
                    )
                except Exception as exc:
                    self._log(
                        "guionista",
                        f"La escena {index} quedó afuera tras los reintentos: {_text(exc, 160)}",
                        model=writer,
                    )
                    bump("guionista", f"Escena {index} salteada.", writer)
                    continue
                bump("guionista", f"Escena {index}: {len(scene['lines'])} líneas.", writer)

                narrative = self._review_safe(
                    "narrativa", request, outline, scene, base, orchestrator, state=state
                )
                characters = self._review_safe(
                    "personajes", request, outline, scene, base, orchestrator, state=state
                )
                bump(
                    "critico",
                    f"Escena {index}: {len(narrative['problems'])} problemas de narrativa.",
                    orchestrator,
                )
                bump(
                    "personajes",
                    f"Escena {index}: {len(characters['problems'])} problemas de personajes.",
                    orchestrator,
                )

                problems = narrative["problems"] + characters["problems"]
                review = {
                    "narrative": narrative["problems"],
                    "characters": characters["problems"],
                }
                scene["review"] = review
                if not problems:
                    bump("editor", f"Escena {index} sin cambios.", writer)
                else:
                    self._log("editor", f"Corrigiendo la escena {index}…", model=writer)
                    try:
                        fixed = self._ask(
                            "editor",
                            f"El editor no cerró la escena {index}.",
                            lambda: self._scene_lines(
                                request, outline, scene_ref, base, writer,
                                problems=problems, previous=scene, state=state,
                                next_goal=next_goal, last=index >= total_scenes,
                            ),
                            model=writer,
                        )
                    except Exception as exc:
                        self._log(
                            "editor",
                            f"La escena {index} se queda como estaba: {_text(exc, 160)}",
                            model=writer,
                        )
                        fixed = {"revised": False}
                    review["edited"] = fixed.get("revised") is not False
                    if review["edited"]:
                        fixed["review"] = review
                        scene = fixed
                        bump("editor", f"Escena {index} reescrita.", writer)
                    else:
                        bump(
                            "editor",
                            f"Escena {index}: la corrección vino vacía, se mantiene la original.",
                            writer,
                        )
                # Cierre de la escena: una frase con el hecho concreto, que es el
                # estado que reciben las siguientes.
                try:
                    summary = self._ask(
                        "arquitecto",
                        f"El continuista no resumió la escena {index}.",
                        lambda: self._scene_summary(outline, scene, base, orchestrator),
                        model=orchestrator,
                    )
                except Exception as exc:
                    self._log(
                        "arquitecto",
                        f"La escena {index} sigue sin resumen: {_text(exc, 160)}",
                        model=orchestrator,
                    )
                    summary = ""
                summary = summary or _fallback_summary(scene)
                scene["summary"] = summary
                last_line = ""
                for line in reversed(scene["lines"]):
                    last_line = _text(line.get("text"), 240)
                    if last_line:
                        break
                state.append(
                    {
                        "numero": index,
                        "titulo": scene_title,
                        "resumen": summary,
                        "last_line": last_line,
                    }
                )
                bump(
                    "arquitecto",
                    f"Escena {index}: estado de la historia actualizado.",
                    orchestrator,
                )
                scenes.append(scene)

            if not scenes:
                raise RuntimeError(
                    "Ninguna escena se pudo escribir después de los reintentos. "
                    "Probá con otra descripción o con un modelo más grande."
                )
            with self._lock:
                steps = [dict(item) for item in self._state["log"]]
                retries = int(self._state.get("retries") or 0)
            story = self._assemble(
                request,
                outline,
                title,
                scenes,
                writer,
                orchestrator,
                steps,
                retries,
                started,
            )
            warnings = _story_checks(story)
            if warnings:
                story.setdefault("generation", {})["warnings"] = warnings
                self._log(
                    "critico",
                    "Revisión final: " + "; ".join(warnings[:3]),
                    model=writer,
                )
            path = self.save(story)
            story_id = story["id"]
            with self._lock:
                self._state.update(
                    {
                        "running": False,
                        "percent": 100,
                        "step": "listo",
                        "label": f"Guardada en {path.name}",
                        "story_id": story_id,
                        "error": None,
                    }
                )
        except Exception as exc:
            with self._lock:
                self._state.update(
                    {
                        "running": False,
                        "step": "error",
                        "label": str(exc),
                        "error": str(exc),
                        "story_id": story_id,
                    }
                )

    def _assemble(
        self,
        request: Dict[str, Any],
        outline: Dict[str, Any],
        title: str,
        scenes: List[Dict[str, Any]],
        writer: str,
        orchestrator: str,
        steps: List[Dict[str, Any]],
        retries: int,
        started: float,
    ) -> Dict[str, Any]:
        voices = {item["name"]: item["voice"] for item in request["participants"]}
        fallback = request["participants"][0]["voice"]
        lines_total = 0
        words = 0
        for scene in scenes:
            for line in scene["lines"]:
                line["voice"] = voices.get(line["participant"], fallback)
                lines_total += 1
                words += len(line["text"].split())
        stamp = datetime.now()
        return {
            "version": 1,
            "id": f"{stamp.strftime('%Y%m%d-%H%M%S')}-{_slug(title)}",
            "title": title,
            "category": request["category"],
            "category_label": self.category(request["category"])["label"],
                        "description": request["description"],
            "elements": request.get("elements", ""),
            "prompt": request["prompt"],
            "premise": outline["premisa"],
            "characters": outline["personajes"],
            "participants": request["participants"],
            "scenes": scenes,
            "model": writer,
            "orchestrator": orchestrator,
            "created_at": stamp.isoformat(timespec="seconds"),
            # Todo lo que hizo falta para llegar a esta historia, guardado con
            # ella: la idea original, la duración, los modelos y los pasos de
            # cada agente.
            "generation": {
                "idea": request["idea"],
                "minutes": request["minutes"],
                "target_words": request["target_words"],
                "category": request["category"],
                "category_label": self.category(request["category"])["label"],
                "orchestrator": orchestrator,
                "writer": writer,
                "started_at": datetime.fromtimestamp(started).isoformat(timespec="seconds"),
                "seconds": round(time.time() - started, 1),
                "retries": retries,
                "steps": steps,
            },
            "stats": {
                "scenes": len(scenes),
                "lines": lines_total,
                "words": words,
                # Minutos de audio esperados: así se ve si se respetó la duración.
                "narration_minutes": round(words / WORDS_PER_MINUTE, 1),
                "seconds": round(time.time() - started, 1),
            },
        }

    # ------------------------------------------------------------------ audio
    @staticmethod
    def _engine_for(voice: str) -> str:
        for engine, voices in TTS_VOICES.items():
            if voice in voices:
                return engine
        return "supertonic"

    def audio_path(self, story_id: str) -> Path:
        self._path(story_id)  # valida el identificador
        return self.dir / "audio" / f"{story_id}.wav"

    def audio_info(self, story_id: str) -> Dict[str, Any]:
        try:
            path = self.audio_path(story_id)
        except ValueError:
            return {"url": None, "seconds": 0.0, "bytes": 0, "updated": 0.0}
        if not path.exists():
            return {"url": None, "seconds": 0.0, "bytes": 0, "updated": 0.0}
        seconds = 0.0
        try:
            with wave.open(str(path), "rb") as handle:
                rate = handle.getframerate() or 24000
                seconds = handle.getnframes() / rate
        except Exception:
            seconds = 0.0
        stat = path.stat()
        return {
            "url": f"/api/stories/audio/{path.name}",
            "seconds": round(seconds, 1),
            "bytes": stat.st_size,
            "updated": stat.st_mtime,
        }

    def audio_status(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._audio)

    def start_audio(self, story_id: str) -> Dict[str, Any]:
        """Synthesize the whole story into one WAV, in a background thread."""
        if self.tts is None:
            raise RuntimeError("El motor de voz no está disponible.")
        story = self.load(story_id)
        with self._lock:
            if self._audio["running"]:
                raise RuntimeError("Ya se está generando un audio. Esperá a que termine.")
            self._audio = {
                **self._empty_audio(),
                "running": True,
                "story_id": story_id,
                "label": "Preparando las voces…",
            }
        threading.Thread(target=self._render_audio, args=(story,), daemon=True).start()
        return self.audio_status()

    def _render_audio(self, story: Dict[str, Any]) -> None:
        story_id = str(story.get("id") or "")
        blocks = _audio_blocks(story)
        total = len(blocks)
        try:
            if not blocks:
                raise RuntimeError("La historia no tiene líneas para leer.")
            path = self.audio_path(story_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            # Se escribe a un archivo temporal, párrafo por párrafo: una historia
            # larga no se acumula entera en memoria ni pisa el audio anterior.
            partial = path.with_suffix(".part")
            frames_written = 0
            try:
                with wave.open(str(partial), "wb") as output:
                    output.setnchannels(1)
                    output.setsampwidth(2)
                    output.setframerate(AUDIO_RATE)
                    for index, (text, voice, pause) in enumerate(blocks, start=1):
                        with self._lock:
                            self._audio.update(
                                {
                                    "line": index,
                                    "lines": total,
                                    "percent": int((index - 1) * 95 / total),
                                    "label": f"Sintetizando el párrafo {index} de {total}…",
                                }
                            )
                        clip = self.tts.synthesize_file(
                            text, {"engine": self._engine_for(voice), "voice": voice}
                        )
                        with wave.open(str(clip), "rb") as handle:
                            rate = handle.getframerate() or AUDIO_RATE
                            samples = array(
                                "h", handle.readframes(handle.getnframes())
                            )
                        samples = _resample(samples, rate, AUDIO_RATE)
                        gap = array("h", bytes(2 * max(0, int(AUDIO_RATE * pause))))
                        output.writeframes(samples.tobytes())
                        output.writeframes(gap.tobytes())
                        frames_written += len(samples) + len(gap)
                partial.replace(path)
            except Exception:
                partial.unlink(missing_ok=True)
                raise
            seconds = round(frames_written / AUDIO_RATE, 1)
            with self._lock:
                self._audio.update(
                    {
                        "running": False,
                        "percent": 100,
                        "line": total,
                        "label": f"Audio listo: {seconds} s en {total} párrafos.",
                        "url": f"/api/stories/audio/{path.name}",
                        "seconds": seconds,
                        "error": None,
                        "updated": time.time(),
                    }
                )
        except Exception as exc:
            with self._lock:
                self._audio.update(
                    {
                        "running": False,
                        "story_id": story_id,
                        "error": str(exc),
                        "label": str(exc),
                    }
                )

    # ------------------------------------------------------------------ tests
    def _test_request(
        self,
        minutes: float = 1.0,
        scenes: int = 1,
        category: str = "terror",
    ) -> Dict[str, Any]:
        """Pedido fijo para comparar modelos sin escribir la historia entera."""
        return self._request(
            {
                "idea": (
                    "Una farera descubre que el faro se apaga solo cada noche y alguien "
                    "contesta desde el mar."
                ),
                "description": (
                    "Cada noche el faro de la isla se apaga once minutos. Ana, la farera, "
                    "encuentra una linterna que no es suya y una voz que la llama por su "
                    "nombre desde el agua."
                ),
                "prompt": (
                    "Narrá en primera persona, con tensión creciente y detalles "
                    "sensoriales. Cerrá con una revelación concreta."
                ),
                "category": category,
                "minutes": minutes,
                "scenes": scenes,
                "participants": [
                    {
                        "name": "Narrador",
                        "voice": "F1",
                        "role": "narrador",
                        "personality": "Cuenta la historia con calma y tensión creciente.",
                    },
                    {
                        "name": "Ana",
                        "voice": "F2",
                        "role": "personaje",
                        "personality": "Farera pragmática: habla poco, duda de todo.",
                    },
                ],
            }
        )

    @staticmethod
    def _test_outline() -> Dict[str, Any]:
        return {
            "titulo": "El faro apagado",
            "premisa": (
                "Ana cuida un faro que se apaga solo cada noche; una voz la llama desde "
                "el agua y le dice que hace once años ella no debió salir viva."
            ),
            "personajes": [
                {
                    "nombre": "Ana",
                    "rol": "protagonista",
                    "descripcion": "Farera de 38 años, pragmática, no cree en fantasmas.",
                }
            ],
            "escenas": [
                {
                    "numero": 1,
                    "titulo": "Once minutos",
                    "objetivo": "Ana ve la linterna ajena en la sala de máquinas.",
                }
            ],
        }

    def tests(self) -> List[Dict[str, Any]]:
        """Catálogo de pruebas que la app ejecuta bajo demanda."""
        installed = self.installed_models()
        planner = self.default_orchestrator(installed) or DEFAULT_ORCHESTRATOR
        writer = self.default_writer(installed) or DEFAULT_WRITER
        items = [
            {
                "id": "json",
                "label": "Lectura de JSON de cualquier modelo",
                "kind": "offline",
                "models": [],
                "prompt": "json_object",
                "detail": "Diez respuestas raras (markdown, razonamiento, comas de más, listas).",
            },
            {
                "id": "parrafos",
                "label": "Audio por párrafos, sin cortes",
                "kind": "offline",
                "models": [],
                "prompt": "_audio_blocks",
                "detail": "Agrupa 12 líneas por hablante y mide la pausa resultante.",
            },
            {
                "id": "plan-1",
                "label": "Plan de 1 minuto",
                "kind": "modelo",
                "models": [planner],
                "prompt": "orquestador/plan",
                "detail": "Pide el plan y verifica que traiga las escenas de la duración.",
            },
            {
                "id": "plan-10",
                "label": "Plan de 10 minutos",
                "kind": "modelo",
                "models": [planner],
                "prompt": "orquestador/plan",
                "detail": "La duración larga es donde más se pierden escenas.",
            },
            {
                "id": "plan-15",
                "label": "Plan de 15 minutos",
                "kind": "modelo",
                "models": [planner],
                "prompt": "orquestador/plan",
                "detail": "Duración larga con muchas escenas: el JSON de plan más largo.",
            },
            {
                "id": "escena",
                "label": "Guionista: una escena de terror",
                "kind": "modelo",
                "models": [writer],
                "prompt": "guionista/escena",
                "detail": "Cuenta palabras y bloques: la escena tiene que llegar al objetivo.",
            },
            {
                "id": "critico",
                "label": "Crítico sobre una escena floja",
                "kind": "modelo",
                "models": [planner],
                "prompt": "critico/escena",
                "detail": "Escena con frases vacías: tiene que devolver al menos un problema.",
            },
            {
                "id": "continuista",
                "label": "Continuista: resumen de la escena",
                "kind": "modelo",
                "models": [planner],
                "prompt": "arquitecto/continuista",
                "detail": "Resumen de una frase con el hecho concreto de la escena.",
            },
            {
                "id": "historia-1",
                "label": "Historia completa de 1 minuto",
                "kind": "completo",
                "models": [planner, writer],
                "prompt": "todos",
                "detail": "Pipeline entero (plan, escena, revisiones, resumen y guardado), con tope de duración.",
            },
        ]
        offline = [
            (
                "personajes",
                "Personajes: sin narrador y con tope de 3",
                "El plan trae un «Narrador» y nombres repetidos; la app los depura.",
            ),
            (
                "voces",
                "Líneas atadas a voces reales",
                "Un hablante inventado no puede terminar con la voz del narrador.",
            ),
            (
                "categorias",
                "Consignas de categoría completas",
                "Cada categoría tiene promesa, gancho y una forma de cerrar.",
            ),
            (
                "plantillas",
                "Plantillas ejecutables",
                "Cada plantilla arma un pedido válido, con su categoría y minutos.",
            ),
            (
                "estructura",
                "Historia completa, sin fragmentos",
                "Escenas repetidas, sin cierre o con hablantes fuera del reparto fallan.",
            ),
        ]
        for index, (test_id, label, detail) in enumerate(offline):
            items.insert(
                2 + index,
                {
                    "id": test_id,
                    "label": label,
                    "kind": "offline",
                    "models": [],
                    "prompt": test_id,
                    "detail": detail,
                },
            )
        # Una prueba de plan y otra de escena por categoría: así se ve cuál
        # consigna y cuál modelo producen una historia completa.
        for meta in self.categories():
            items.append(
                {
                    "id": f"plan-{meta['id']}",
                    "label": f"Plan · {meta['label']}",
                    "kind": "modelo",
                    "models": [planner],
                    "prompt": "orquestador/plan",
                    "detail": (
                        "Comprueba escenas, gancho y hasta 3 personajes con voz "
                        "para esta categoría."
                    ),
                }
            )
            items.append(
                {
                    "id": f"escena-{meta['id']}",
                    "label": f"Escena · {meta['label']}",
                    "kind": "modelo",
                    "models": [writer],
                    "prompt": "guionista/escena",
                    "detail": (
                        "Cuenta palabras, bloques y verifica que nadie hable fuera "
                        "del reparto."
                    ),
                }
            )
        for minutes in (3, 10):
            items.append(
                {
                    "id": f"historia-{minutes}",
                    "label": f"Historia completa de {minutes} minutos",
                    "kind": "completo",
                    "models": [planner, writer],
                    "prompt": "todos",
                    "detail": (
                        "Pipeline entero y revisión final: una sola historia, sin "
                        "escenas repetidas ni hablantes fuera del reparto."
                    ),
                }
            )
        # Cada plantilla se puede correr entera desde los tests: así se ve si el
        # brief, la categoría y la duración producen una historia completa.
        for template in STORY_TEMPLATES:
            items.append(
                {
                    "id": f"plantilla-{template['id']}",
                    "label": f"Plantilla · {template['label']}",
                    "kind": "completo",
                    "models": [planner, writer],
                    "prompt": "todos",
                    "detail": (
                        f"{template['minutes']} min · {template['category']} · "
                        "historia completa desde la plantilla."
                    ),
                }
            )
        for item in items:
            item["result"] = self._test_results.get(item["id"])
        return items

    def _test_json(self) -> str:
        from .ai import json_object

        samples = [
            '{"ok": true, "problemas": []}',
            '```json\n{"ok": true, "problemas": ["repite el cierre"]}\n```',
            '<think>el cierre es débil</think>{"ok": true, "problemas": []}',
            'Claro, acá va el JSON:\n{"ok": true, "problemas": [],}',
            '{"ok": true, "problemas": ["dijo «no puedo» y no pasa nada"]}',
            '[{"titulo": "El faro"}, {"numero": 1}]',
            "{'ok': True, 'problemas': []}",
            '{"ok": true, "problemas": ["coma, dentro del texto"]}\n\nEspero que sirva.',
            '{\n  "ok": true,\n  "problemas": [\n    "una línea",\n  ]\n}',
            '{"ok": true, "problemas": ["texto con salto\\nde línea"]}',
        ]
        failed = []
        for index, sample in enumerate(samples, start=1):
            try:
                data = json_object(sample)
                if not isinstance(data, dict) or not data:
                    failed.append(index)
            except Exception:
                failed.append(index)
        if failed:
            raise RuntimeError(
                f"Fallaron las respuestas {failed} de {len(samples)}. Un modelo "
                "real volvería a fallar en esas formas."
            )
        return f"{len(samples)} de {len(samples)} respuestas leídas como objeto JSON."

    def _test_parrafos(self) -> str:
        lines = []
        for index in range(12):
            speaker = "Ana" if index % 4 == 3 else "Narrador"
            voice = "F2" if speaker == "Ana" else "F1"
            lines.append(
                {
                    "participant": speaker,
                    "voice": voice,
                    "text": (
                        f"Frase {index + 1} del párrafo de prueba, con una idea concreta "
                        "y un cierre que no queda abierto"
                    ),
                }
            )
        blocks = _audio_blocks({"scenes": [{"lines": lines}]})
        if not blocks:
            raise RuntimeError("El agrupador no devolvió párrafos.")
        if len(blocks) >= len(lines):
            raise RuntimeError(
                f"{len(blocks)} párrafos para {len(lines)} líneas: la voz seguiría cortada."
            )
        broken = [item[0] for item in blocks if item[0][-1] not in ".!?…"]
        if broken:
            raise RuntimeError("Un párrafo quedó sin cierre de frase y se leería cortado.")
        longest = max(len(item[0]) for item in blocks)
        return (
            f"{len(blocks)} párrafos desde {len(lines)} líneas "
            f"(párrafo más largo: {longest} caracteres, pausa de {AUDIO_GAP} s)."
        )

    def _test_personajes(self) -> str:
        raw = [
            {
                "nombre": "Narrador",
                "genero": "femenino",
                "rol": "protagonista",
                "personalidad": "cuenta la historia",
            },
            {
                "nombre": "Ana",
                "genero": "femenino",
                "rol": "protagonista",
                "personalidad": "farera pragmática",
            },
            {
                "nombre": "ana",
                "genero": "femenino",
                "rol": "secundario",
                "personalidad": "nombre repetido",
            },
            {
                "nombre": "Beto",
                "genero": "masculino",
                "rol": "secundario",
                "personalidad": "pescador",
            },
            {
                "nombre": "Carla",
                "genero": "femenino",
                "rol": "secundario",
                "personalidad": "médica",
            },
            {
                "nombre": "Diego",
                "genero": "masculino",
                "rol": "secundario",
                "personalidad": "vecino",
            },
        ]
        clean = _plan_characters(raw)
        if len(clean) != MAX_SPEAKING_CHARACTERS:
            raise RuntimeError(
                f"Quedaron {len(clean)} personajes y el tope es "
                f"{MAX_SPEAKING_CHARACTERS}."
            )
        if any(is_narrator_name(item["nombre"]) for item in clean):
            raise RuntimeError("El narrador quedó en la lista de personajes.")
        if len({item["nombre"].lower() for item in clean}) != len(clean):
            raise RuntimeError("Quedaron nombres repetidos.")
        cast = self._cast_for(clean)
        if len(cast) != 1 + len(clean):
            raise RuntimeError(
                f"El reparto tiene {len(cast)} voces para 1 narrador y "
                f"{len(clean)} personajes."
            )
        return (
            f"{len(cast)} voces: 1 narrador + {len(clean)} personajes "
            f"desde {len(raw)} nombres del plan."
        )

    def _test_voces(self) -> str:
        request = self._test_request(1, 1)
        lines = [
            {"participant": "NARRADOR", "text": "El faro se apagó a las tres once."},
            {"participant": "Alicia", "text": "No estoy sola acá afuera."},
            {"participant": "Ana", "text": "Esta linterna no es mía."},
        ]
        bound = _bind_lines(lines, request["participants"])
        names = [line["participant"] for line in bound]
        if len(bound) != len(lines):
            raise RuntimeError("Se perdieron líneas al atar los hablantes.")
        if set(names) - {"Narrador", "Ana"}:
            raise RuntimeError("Una línea quedó con un hablante que no está en el reparto.")
        if names.count("Narrador") != 2:
            raise RuntimeError("El hablante desconocido no cayó en el narrador.")
        return (
            "3 líneas atadas: 2 al narrador, 1 a Ana. «Alicia» no entra al "
            "reparto ni recibe otra voz."
        )

    def _test_categorias(self) -> str:
        items = self.categories()
        if len(items) < 4:
            raise RuntimeError(f"Hay {len(items)} categorías: faltan consignas.")
        for item in items:
            if len(item["prompt"].split()) < 18:
                raise RuntimeError(
                    f"La categoría «{item['label']}» tiene una consigna demasiado corta."
                )
            text = (item["brief"] + " " + item["prompt"]).lower()
            if not any(
                key in text
                for key in ("cerr", "cierre", "giro", "revela", "resolv", "resuel")
            ):
                raise RuntimeError(
                    f"La categoría «{item['label']}» no pide un cierre concreto."
                )
        return f"{len(items)} categorías con promesa, desarrollo y cierre: " + ", ".join(
            item["label"] for item in items
        )

    def _test_plantillas(self) -> str:
        seen = set()
        narrator = self._test_request()["participants"][0]
        for item in STORY_TEMPLATES:
            if item["id"] in seen:
                raise RuntimeError(f"Plantilla repetida: {item['id']}.")
            seen.add(item["id"])
            if item["category"] not in self._categories:
                raise RuntimeError(
                    f"La plantilla «{item['label']}» usa una categoría desconocida."
                )
            request = self._request(
                {
                    "idea": item["idea"],
                    "description": item["description"],
                    "elements": item["elements"],
                    "prompt": item["prompt"],
                    "category": item["category"],
                    "minutes": item["minutes"],
                    "participants": [narrator],
                }
            )
            if request["category"] != item["category"]:
                raise RuntimeError(f"La plantilla «{item['label']}» perdió la categoría.")
            if request["scenes"] < 1:
                raise RuntimeError(f"La plantilla «{item['label']}» quedó sin escenas.")
        return (
            f"{len(STORY_TEMPLATES)} plantillas válidas: "
            + ", ".join(item["label"] for item in STORY_TEMPLATES)
            + "."
        )

    def _test_estructura(self) -> str:
        base = self._test_outline()
        good = {
            "participants": self._test_request()["participants"],
            "scenes": [
                {
                    "number": 1,
                    "lines": [{"participant": "Ana", "text": "Esta linterna no es mía."}],
                    "summary": "Ana encuentra una linterna ajena en la sala de máquinas.",
                },
                {
                    "number": 2,
                    "lines": [{"participant": "Narrador", "text": "La puerta del mar quedó abierta."}],
                    "summary": "La puerta del mar amanece abierta y la voz vuelve por radio.",
                },
            ],
        }
        bad = {
            "participants": [
                {
                    "name": "Narrador",
                    "role": "personaje",
                    "voice": "F1",
                },
                {"name": "Ana", "role": "narrador", "voice": "F2"},
            ],
            "scenes": [
                {
                    "number": 1,
                    "lines": [{"participant": "Alicia", "text": "Hola."}],
                    "summary": "El faro se apaga.",
                },
                {
                    "number": 2,
                    "lines": [{"participant": "Ana", "text": "Otra vez."}],
                    "summary": "El faro se apaga.",
                },
            ],
        }
        problems = _story_checks(bad)
        if not problems:
            raise RuntimeError("Una historia repetida y fuera del reparto pasó como válida.")
        if _story_checks(good):
            raise RuntimeError(
                "Una historia completa se marcó como rota: "
                + "; ".join(_story_checks(good))
            )
        return (
            f"{len(problems)} problemas detectados en la historia repetida y 0 en "
            f"la completa · premisa: {base['premisa'][:70]}"
        )

    def _test_plan_category(self, category: str) -> str:
        minutes = 1
        request = self._test_request(minutes, 1, category)
        started = time.time()
        draft = self._plan_with_retries(
            request["idea"],
            category,
            minutes,
            self.base_url(),
            self.default_orchestrator(),
            [],
            started,
        )
        expected = _scenes_for(minutes)
        if len(draft["scenes"]) != expected:
            raise RuntimeError(
                f"Devolvió {len(draft['scenes'])} escenas y la duración pide "
                f"{expected}."
            )
        if len(draft["characters"]) > MAX_SPEAKING_CHARACTERS:
            raise RuntimeError(
                f"{len(draft['characters'])} personajes con voz: el máximo es "
                f"{MAX_SPEAKING_CHARACTERS}."
            )
        if any(is_narrator_name(item["nombre"]) for item in draft["characters"]):
            raise RuntimeError("El plan listó al narrador como personaje.")
        if any(len(item["objetivo"].split()) < 4 for item in draft["scenes"]):
            raise RuntimeError("Una escena tiene un objetivo vacío o de una palabra.")
        return (
            f"{len(draft['scenes'])} escenas · {len(draft['characters'])} personajes · "
            f"«{draft['title']}»"
        )

    def _test_scene_category(self, category: str) -> str:
        request = self._test_request(1, 1, category)
        scene = self._scene_lines(
            request,
            self._test_outline(),
            {
                "numero": 1,
                "titulo": "Once minutos",
                "objetivo": "Ana ve la linterna ajena y encuentra la puerta abierta.",
            },
            self.base_url(),
            self.default_writer(),
        )
        names = {item["name"] for item in request["participants"]}
        speakers = {line["participant"] for line in scene["lines"]}
        if speakers - names:
            raise RuntimeError(
                "Hablantes fuera del reparto: " + ", ".join(sorted(speakers - names))
            )
        words = sum(len(line["text"].split()) for line in scene["lines"])
        if len(scene["lines"]) < 2 or words < 100:
            raise RuntimeError(
                f"Escena corta: {len(scene['lines'])} bloques y {words} palabras."
            )
        return (
            f"{len(scene['lines'])} bloques · {words} palabras · "
            f"hablan: {', '.join(sorted(speakers))} · cierre: "
            f"{scene['lines'][-1]['text'][-80:]}"
        )

    def _test_plan(self, minutes: float) -> str:
        request = self._test_request(minutes, max(1, _scenes_for(minutes)))
        started = time.time()
        steps: List[Dict[str, Any]] = []
        draft = self._plan_with_retries(
            request["idea"],
            request["category"],
            minutes,
            self.base_url(),
            self.default_orchestrator(),
            steps,
            started,
        )
        expected = _scenes_for(minutes)
        got = len(draft["scenes"])
        if got != expected:
            raise RuntimeError(
                f"Devolvió {got} escenas y la duración pide {expected}: el guion no "
                "llegaría a los minutos pedidos."
            )
        return f"{got} escenas · «{draft['title']}» · {draft['premise'][:140]}"

    def _test_scene(self) -> str:
        request = self._test_request(1.0, 1)
        scene = self._scene_lines(
            request,
            self._test_outline(),
            {
                "numero": 1,
                "titulo": "Once minutos",
                "objetivo": "Ana ve la linterna ajena y encuentra la puerta abierta.",
            },
            self.base_url(),
            self.default_writer(),
        )
        words = sum(len(line["text"].split()) for line in scene["lines"])
        if len(scene["lines"]) < 2 or words < 100:
            raise RuntimeError(
                f"Escena corta: {len(scene['lines'])} bloques y {words} palabras."
            )
        return (
            f"{len(scene['lines'])} bloques · {words} palabras · "
            f"cierre: {scene['lines'][-1]['text'][-90:]}"
        )

    def _test_critico(self) -> str:
        request = self._test_request(1.0, 1)
        scene = {
            "number": 1,
            "title": "Once minutos",
            "lines": [
                {"participant": "Ana", "text": "¿Qué? ¿Cómo puede ser? No puede ser."},
                {"participant": "Narrador", "text": "El mar brilló y todo quedó en calma."},
                {"participant": "Ana", "text": "El que mató a mi hermano está ahí afuera."},
            ],
        }
        result = self._review(
            "narrativa", request, self._test_outline(), scene, self.base_url(),
            self.default_orchestrator(),
        )
        if not result["problems"]:
            raise RuntimeError(
                "Devolvió 0 problemas en una escena con frases vacías y un dato que "
                "aparece de la nada."
            )
        return f"{len(result['problems'])} problemas: {result['problems'][0][:160]}"

    def _test_continuista(self) -> str:
        request = self._test_request(1.0, 1)
        scene = {
            "number": 1,
            "title": "Once minutos",
            "lines": [
                {"participant": "Narrador", "text": "El faro se apagó a las tres y once."},
                {"participant": "Ana", "text": "Esta linterna no es mía."},
                {"participant": "Narrador", "text": "La puerta del mar quedó abierta."},
            ],
        }
        summary = self._scene_summary(
            self._test_outline(), scene, self.base_url(), self.default_orchestrator()
        )
        if not summary or len(summary.split()) > 45:
            raise RuntimeError(f"Resumen vacío o demasiado largo: {summary[:200]}")
        return summary

    def _story_test(self, payload: Dict[str, Any]) -> str:
        """Corre el pipeline entero en una carpeta temporal y valida el resultado."""
        folder = Path(tempfile.mkdtemp(prefix="story-test-"))
        try:
            service = StoryService(folder, ai=self.ai, categories_path=None, tts=None)
            request = service._request(payload)
            service._run(request)
            state = service._state
            if state.get("error"):
                raise RuntimeError(str(state["error"]))
            story = service.load(str(state.get("story_id") or ""))
            stats = story.get("stats") or {}
            checks = _story_checks(story)
            if checks:
                raise RuntimeError("Historia incompleta: " + "; ".join(checks[:4]))
            if int(stats.get("words") or 0) < request["target_words"] * 0.7:
                raise RuntimeError(
                    f"{stats.get('words')} palabras de {request['target_words']}: "
                    "la historia queda corta para los minutos pedidos."
                )
            # Tope de duración: si la historia se pasa mucho de los minutos pedidos,
            # el test falla (una escena corta no puede durar el doble).
            cap = request["minutes"] * 1.6
            actual = float(stats.get("narration_minutes") or 0)
            if actual > cap:
                raise RuntimeError(
                    f"{actual} min para {request['minutes']} min pedidos: "
                    f"se pasa del tope de {cap:.1f} min."
                )
            return (
                f"«{story['title']}»: {stats.get('scenes')} escenas, "
                f"{stats.get('words')} palabras, {stats.get('narration_minutes')} min, "
                f"{story.get('generation', {}).get('seconds')} s."
            )
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _test_story(self, minutes: float = 1.0, category: str = "terror") -> str:
        payload = {
            "idea": "Una farera descubre que el faro se apaga solo cada noche.",
            "description": (
                "Cada noche el faro se apaga once minutos. Ana encuentra una linterna "
                "ajena y una voz que la llama por su nombre desde el agua."
            ),
            "prompt": "Narrá en primera persona y cerrá con una revelación concreta.",
            "category": category,
            "minutes": minutes,
            "scenes": _scenes_for(minutes),
            "participants": self._test_request()["participants"],
        }
        return self._story_test(payload)

    def _test_template(self, template_id: str) -> str:
        template = next(
            (item for item in STORY_TEMPLATES if item["id"] == template_id), None
        )
        if template is None:
            raise ValueError("Plantilla desconocida.")
        payload = {
            "idea": template["idea"],
            "description": template["description"],
            "elements": template["elements"],
            "prompt": template["prompt"],
            "category": template["category"],
            "minutes": template["minutes"],
            "scenes": _scenes_for(template["minutes"]),
            "participants": self._test_request()["participants"],
        }
        return self._story_test(payload)

    def run_test(self, test_id: str) -> Dict[str, Any]:
        """Ejecuta una prueba y guarda el resultado con tiempos y prompts."""
        clean = str(test_id or "").strip()
        if not any(item["id"] == clean for item in self.tests()):
            raise ValueError("Test desconocido.")
        with self._test_lock:
            if self._state["running"]:
                raise RuntimeError("Hay una historia generándose: esperá a que termine.")
            calls: List[Dict[str, Any]] = []
            original = globals()["chat_json"]
            started = time.time()
            error = ""
            output = ""

            def spy(base_url, model, system, user, **kwargs):
                at = time.time()
                try:
                    data = original(base_url, model, system, user, **kwargs)
                except Exception as exc:
                    calls.append(
                        {
                            "model": model,
                            "ms": int((time.time() - at) * 1000),
                            "ok": False,
                            "error": _text(exc, 240),
                            "system": _text(system, 300),
                            "prompt": _text(user, 900),
                        }
                    )
                    raise
                calls.append(
                    {
                        "model": model,
                        "ms": int((time.time() - at) * 1000),
                        "ok": True,
                        "error": "",
                        "system": _text(system, 300),
                        "prompt": _text(user, 900),
                    }
                )
                return data

            globals()["chat_json"] = spy
            try:
                if clean == "json":
                    output = self._test_json()
                elif clean == "parrafos":
                    output = self._test_parrafos()
                elif clean == "plan-1":
                    output = self._test_plan(1)
                elif clean == "plan-10":
                    output = self._test_plan(10)
                elif clean == "plan-15":
                    output = self._test_plan(15)
                elif clean == "escena":
                    output = self._test_scene()
                elif clean == "critico":
                    output = self._test_critico()
                elif clean == "continuista":
                    output = self._test_continuista()
                elif clean == "historia-1":
                    output = self._test_story()
                elif clean == "personajes":
                    output = self._test_personajes()
                elif clean == "voces":
                    output = self._test_voces()
                elif clean == "categorias":
                    output = self._test_categorias()
                elif clean == "plantillas":
                    output = self._test_plantillas()
                elif clean.startswith("plantilla-"):
                    output = self._test_template(clean[10:])
                elif clean == "estructura":
                    output = self._test_estructura()
                elif clean.startswith("historia-"):
                    output = self._test_story(float(clean.split("-", 1)[1]))
                elif clean.startswith("plan-") and clean[5:] in self._categories:
                    output = self._test_plan_category(clean[5:])
                elif clean.startswith("escena-") and clean[7:] in self._categories:
                    output = self._test_scene_category(clean[7:])
                else:
                    raise ValueError("Test desconocido.")
            except Exception as exc:
                error = _text(exc, 500)
            finally:
                globals()["chat_json"] = original
            result = {
                "id": clean,
                "ok": not error,
                "error": error,
                "output": output,
                "ms": int((time.time() - started) * 1000),
                "calls": calls[-8:],
                "checked_at": datetime.now().isoformat(timespec="seconds"),
            }
            with self._lock:
                self._test_results[clean] = result
            return result

    # ---------------------------------------------------------------- storage
    def _path(self, story_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,90}", str(story_id or "")):
            raise ValueError("Identificador de historia inválido.")
        return self.dir / f"{story_id}.json"

    def save(self, story: Dict[str, Any]) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self._path(story["id"])
        if path.exists():
            story["id"] = f"{story['id']}-{uuid.uuid4().hex[:4]}"
            path = self._path(story["id"])
        path.write_text(
            json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return path

    def list(self) -> List[Dict[str, Any]]:
        if not self.dir.is_dir():
            return []
        items: List[Dict[str, Any]] = []
        files = sorted(
            self.dir.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True
        )
        for file in files:
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except Exception:
                continue
            stats = data.get("stats") or {}
            generation = data.get("generation") or {}
            story_id = data.get("id") or file.stem
            try:
                has_audio = self.audio_path(story_id).exists()
            except ValueError:
                has_audio = False
            scenes = data.get("scenes") or []
            first_scene = scenes[0] if scenes and isinstance(scenes[0], dict) else {}
            first_line = ""
            for line in first_scene.get("lines") or []:
                if isinstance(line, dict) and str(line.get("text") or "").strip():
                    first_line = str(line.get("text")).strip()
                    break
            items.append(
                {
                    "id": data.get("id") or file.stem,
                    "title": data.get("title") or file.stem,
                    "category_label": data.get("category_label") or "",
                    "created_at": data.get("created_at") or "",
                    "description": data.get("description") or "",
                    # Texto corto para el preview de la card: la primera línea narrada.
                    "preview": _text(first_line, 180),
                    "premise": _text(data.get("premise"), 180),
                    "idea": generation.get("idea") or data.get("prompt") or "",
                    "minutes": generation.get("minutes"),
                    "orchestrator": data.get("orchestrator") or generation.get("orchestrator") or "",
                    "writer": generation.get("writer") or data.get("model") or "",
                    "steps": len(generation.get("steps") or []),
                    "scenes": stats.get("scenes") or len(data.get("scenes") or []),
                    "lines": stats.get("lines") or 0,
                    "words": stats.get("words") or 0,
                    "file": file.name,
                    "has_audio": has_audio,
                }
            )
        return items

    def load(self, story_id: str) -> Dict[str, Any]:
        path = self._path(story_id)
        if not path.exists():
            raise FileNotFoundError("No encontramos esa historia.")
        return json.loads(path.read_text(encoding="utf-8"))

    def delete(self, story_id: str) -> bool:
        path = self._path(story_id)
        if not path.exists():
            return False
        path.unlink()
        return True
