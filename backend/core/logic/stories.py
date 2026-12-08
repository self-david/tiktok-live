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
import threading
import time
import uuid
import wave
from array import array
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from .ai import chat_json, get_json
    from .settings import TTS_VOICES
except ImportError:  # PyInstaller / direct script mode
    from core.logic.ai import chat_json, get_json
    from core.logic.settings import TTS_VOICES

DEFAULT_CATEGORIES: List[Dict[str, str]] = [
    {
        "id": "terror",
        "label": "Terror",
        "brief": (
            "Historia de terror en primera persona, con tensión creciente, detalles "
            "sensoriales y un final inquietante. Sin gore explícito."
        ),
        "prompt": (
            "Narrá en primera persona y dosificá la información: el miedo crece con lo "
            "que no se muestra. Cerrá con una imagen inquietante, sin explicarla del todo."
        ),
    },
    {
        "id": "reddit",
        "label": "Historias de Reddit",
        "brief": (
            "Relato en primera persona con formato de Reddit (r/HistoriasDeReddit), "
            "confesional y honesto, con un giro final del estilo «¿y si el culpable soy yo?»."
        ),
        "prompt": (
            "Escribí como quien confiesa algo en un foro: directo, con detalles de la vida "
            "cotidiana y un giro final que reordene todo lo anterior."
        ),
    },
    {
        "id": "misterio",
        "label": "Misterio / policial",
        "brief": (
            "Misterio con pistas sembradas desde el principio y una revelación final "
            "que cierra todos los cabos."
        ),
        "prompt": (
            "Plantá pistas concretas y verificables en las primeras escenas y resolvé con "
            "una revelación que explique cada una, sin trampas ni datos nuevos al final."
        ),
    },
    {
        "id": "leyenda",
        "label": "Leyenda urbana",
        "brief": (
            "Leyenda urbana contada como si fuera real, con un testigo y un detalle "
            "imposible de explicar."
        ),
        "prompt": (
            "Contala como un testimonio real y verificable, con un testigo identificable y "
            "un único detalle que no cierra con ninguna explicación lógica."
        ),
    },
]

DEFAULT_SCENES = 4
# Una escena ronda el minuto de narración, así que el tope de escenas tiene que
# cubrir la duración pedida: 40 escenas ≈ 40 minutos (145 palabras por minuto).
MAX_SCENES = 40
MAX_STORY_MINUTES = 40
MAX_PARTICIPANTS = 8
# Pausa entre líneas al unir el audio de una historia, en segundos.
AUDIO_GAP = 0.35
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
PLANNER_HINTS = ("nemotron",)
WRITER_MODELS = (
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
WORDS_PER_MINUTE = 145
WORDS_PER_SCENE = 150
# El log alimenta el progreso en vivo y los pasos guardados de la historia.
MAX_LOG = 200


def _slug(text: str, limit: int = 36) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return clean[:limit] or "historia"


def _text(value: Any, limit: int = 600) -> str:
    return " ".join(str(value or "").split())[:limit]


def _minutes(raw: Any) -> float:
    """Duración objetivo de la historia, en minutos."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 3.0
    return max(0.5, min(float(MAX_STORY_MINUTES), round(value, 1)))


def _scenes_for(minutes: float) -> int:
    return max(1, min(MAX_SCENES, int(round(minutes * WORDS_PER_MINUTE / WORDS_PER_SCENE))))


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
        out.append(
            {
                "name": name,
                "voice": voice,
                "role": "narrador" if role.startswith("narra") else "personaje",
                "personality": _text(item.get("personality"), 200),
            }
        )
    return out[:MAX_PARTICIPANTS]


def _cast_block(participants: List[Dict[str, str]]) -> str:
    rows = []
    for item in participants:
        detail = f" ({item['personality']})" if item["personality"] else ""
        rows.append(f"- {item['name']} · rol: {item['role']}{detail}")
    return "\n".join(rows)


def _voice_block(participants: List[Dict[str, str]]) -> str:
    """Personalidad de cada voz: el guionista tiene que respetarla."""
    rows = []
    for item in participants:
        personality = item["personality"] or (
            "sin rasgos definidos: deducilos de la premisa y mantenelos iguales"
        )
        rows.append(f"- {item['name']} · {item['role']} · {personality}")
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
        return str(self.ai.settings.get("base_url") or "http://127.0.0.1:11434").rstrip("/")

    def installed_models(self) -> List[str]:
        try:
            data = get_json(self.base_url() + "/api/tags", 4.0)
        except Exception:
            return []
        names = {
            _text(item.get("name") or item.get("model"), 120)
            for item in data.get("models") or []
            if isinstance(item, dict)
        }
        return sorted(name for name in names if name)

    def default_model(self, installed: Optional[List[str]] = None) -> str:
        models = self.installed_models() if installed is None else installed
        for wanted in FAST_MODELS:
            base = wanted.split(":", 1)[0]
            for name in models:
                if name == wanted or name.startswith(wanted + ":") or name.split(":", 1)[0] == base:
                    return name
        if models:
            return models[0]
        return str(self.ai.settings.get("model") or "")

    def default_orchestrator(self, installed: Optional[List[str]] = None) -> str:
        """Nemotron (o cualquier variante) planifica; si no está, cae al writer."""
        models = self.installed_models() if installed is None else installed
        for name in models:
            base = name.split(":", 1)[0].lower()
            if any(hint in base for hint in PLANNER_HINTS):
                return name
        return self.default_model(models)

    def default_writer(self, installed: Optional[List[str]] = None) -> str:
        """Un modelo narrativo para el guion, más capaz que el de planificar.

        Nunca elige uno diminuto ni uno de más de 40B por parecerse de nombre:
        «llama3:8b» no debe caer en «llama3:70b».
        """
        models = self.installed_models() if installed is None else installed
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
        if not description and not prompt and not idea:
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
            scenes = int(payload.get("scenes") or DEFAULT_SCENES)
        except (TypeError, ValueError):
            scenes = DEFAULT_SCENES
        minutes = _minutes(payload.get("minutes"))
        return {
            "idea": idea or description or prompt,
            "title": _text(payload.get("title"), 120),
            "description": description,
            "prompt": prompt,
            "category": category,
            "minutes": minutes,
            "target_words": _words_for(minutes),
            "participants": participants,
            "scenes": max(1, min(MAX_SCENES, scenes)),
            # Orquestador y redactor viajan por separado: cada uno con su modelo.
            "orchestrator": _text(payload.get("orchestrator"), 120),
            "model": _text(payload.get("model"), 120),
        }

    def start(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        request = self._request(payload)
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Ya hay una historia generándose. Esperá a que termine.")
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
        """Narrador + personajes del plan, sólo con voces de Supertonic."""
        voices = [voice for voice in TTS_VOICES.get("supertonic") or [] if voice]
        if not voices:
            voices = ["F1"]
        cast = [
            {
                "name": "Narrador",
                "voice": voices[0],
                "role": "narrador",
                "personality": "Cuenta la historia: marca el ritmo y la tensión.",
            }
        ]
        for position, item in enumerate(characters, start=1):
            if len(cast) >= MAX_PARTICIPANTS:
                break
            cast.append(
                {
                    "name": item["nombre"],
                    "voice": voices[position % len(voices)],
                    "role": "personaje",
                    "personality": item["personalidad"],
                }
            )
        return cast

    def _plan_draft(
        self,
        idea: str,
        category: str,
        minutes: float,
        base: str,
        model: str,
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
            f"Categoría: {meta['label']}. {meta['brief']} {meta['prompt']}"
        )
        user = (
            f"Idea del autor: {idea}\n"
            f"Categoría elegida: {meta['label']} (no la cambies).\n"
            f"Duración objetivo: {minutes:g} minutos de narración, alrededor de "
            f"{words} palabras repartidas en {scenes_wanted} escenas de "
            f"~{round(words / scenes_wanted)} palabras cada una.\n\n"
            "Armá el plan completo. El título tiene que ser corto y con gancho; la "
            "descripción resume la historia en dos o tres frases; el prompt inicial "
            "explica cómo contarla (voz, tono, punto de vista y giro final).\n"
            f"Devolvé exactamente {scenes_wanted} escenas, numeradas desde 1 y con un "
            "objetivo concreto cada una; cada escena tiene que cerrar con un hecho "
            "concreto (un objeto que cambia de lugar, una decisión o una revelación).\n"
            "Máximo 4 personajes con nombres propios distintos.\n"
            "Devolvé JSON con esta forma exacta:\n"
            '{"titulo": "string", "descripcion": "string", "prompt_inicial": "string", '
            '"premisa": "string", '
            '"personajes": [{"nombre": "string", "rol": "protagonista|antagonista|secundario", "personalidad": "string"}], '
            '"escenas": [{"numero": 1, "titulo": "string", "objetivo": "string"}]}'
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
        characters: List[Dict[str, str]] = []
        for item in data.get("personajes") or []:
            if not isinstance(item, dict):
                continue
            name = _text(item.get("nombre") or item.get("name"), 60)
            if not name:
                continue
            characters.append(
                {
                    "nombre": name,
                    "rol": _text(item.get("rol") or item.get("role"), 40) or "secundario",
                    "personalidad": _text(item.get("personalidad") or item.get("personality"), 220),
                }
            )
        scenes_out: List[Dict[str, Any]] = []
        raw_scenes = [item for item in (data.get("escenas") or []) if isinstance(item, dict)]
        for index, item in enumerate(raw_scenes[:MAX_SCENES], start=1):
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
        return {
            "title": _text(data.get("titulo") or data.get("title"), 120) or _text(idea, 80),
            "description": _text(data.get("descripcion") or data.get("description"), 900),
            "prompt": _text(data.get("prompt_inicial") or data.get("prompt"), 900),
            "premise": _text(data.get("premisa") or data.get("premise"), 800),
            "characters": characters[:4],
            "scenes": scenes_out,
        }

    def plan(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Rellena el panel de nueva historia a partir de una idea y minutos.

        Devuelve el borrador completo (título, descripción, prompt inicial,
        escenas y participantes) sin escribir todavía la historia: el autor lo
        revisa, lo edita y recién ahí genera.
        """
        idea = _text(payload.get("idea") or payload.get("prompt"), 1200)
        if not idea:
            raise ValueError("Escribí la idea de la historia.")
        category = str(payload.get("category") or "").strip().lower()
        if category not in self._categories:
            raise ValueError("Categoría desconocida.")
        minutes = _minutes(payload.get("minutes"))
        installed = self.installed_models()
        model = _text(payload.get("orchestrator"), 120) or self.default_orchestrator(installed)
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
        draft = None
        for attempt in range(1, 3):
            try:
                draft = self._plan_draft(idea, category, minutes, base, model)
            except Exception as exc:
                if attempt >= 2:
                    raise RuntimeError(
                        f"El orquestador no pudo planificar: {_text(exc, 240)}"
                    ) from exc
                steps.append(
                    {
                        "agent": "orquestador",
                        "model": model,
                        "text": f"Reintento: {_text(exc, 160)}",
                        "ms": int((time.time() - started) * 1000),
                    }
                )
                time.sleep(1.0)
                continue
            break
        if draft is None:
            raise RuntimeError("El orquestador no devolvió un plan para la historia.")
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
            f"Categoría: {category['label']}. {category['brief']} {category['prompt']}"
        )
        user = (
            f"Descripción del autor: {request['description'] or '(sin descripción)'}\n"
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
            "situación, no una atmósfera.\n"
            "Devolvé JSON con esta forma exacta:\n"
            '{"titulo": "string", "premisa": "string", '
            '"personajes": [{"nombre": "string", "rol": "protagonista|antagonista|secundario", "descripcion": "string"}], '
            '"escenas": [{"numero": 1, "titulo": "string", "objetivo": "string"}]}'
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
        characters = [item for item in (data.get("personajes") or []) if isinstance(item, dict)]
        return {
            "titulo": _text(data.get("titulo"), 120),
            "premisa": _text(data.get("premisa"), 800),
            "personajes": characters,
            "escenas": scenes[: request["scenes"]],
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
            f"Categoría: {category['label']}. {category['brief']} {category['prompt']}"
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
        user = (
            f"Historia: {outline['titulo']}\nPremisa: {outline['premisa']}\n\n"
            f"Personajes: {json.dumps(outline['personajes'], ensure_ascii=False)[:1200]}\n\n"
            f"{_state_block(state)}"
            f"Escena {scene.get('numero', 1)}: {_text(scene.get('titulo'), 160)}. "
            f"Objetivo: {_text(scene.get('objetivo'), 300)}\n\n"
            "Voces (usá estos nombres exactos; cada uno habla y actúa según su "
            "personalidad, y el narrador no es un personaje):\n"
            f"{_voice_block(request['participants'])}\n"
            f"{revision}"
            f"{closing}\n"
            "Escribí entre 10 y 18 líneas alternando narrador y personajes; la escena "
            f"entera tiene que rondar las {per_scene} palabras. Cada línea es una sola "
            "intervención, de hasta 400 caracteres, sin acotaciones técnicas ni "
            "encabezados.\n"
            'Devolvé JSON: {"numero": 1, "lineas": [{"participante": "string", "texto": "string"}]}'
        )
        data = chat_json(base, model, system, user, max_tokens=1400, temperature=0.8)
        raw_lines = None
        for key in ("lineas", "lines", "diálogo", "dialogo", "intervenciones"):
            value = data.get(key)
            if isinstance(value, list) and value:
                raw_lines = value
                break
        lines = []
        for item in raw_lines or []:
            # Modelos chicos devuelven a veces ["Narrador: texto", ...].
            if isinstance(item, str):
                speaker, _, rest = item.partition(":")
                speaker, text = _text(speaker, 60), _text(rest or item, 500)
                if speaker and text:
                    lines.append({"participant": speaker, "text": text})
                continue
            if not isinstance(item, dict):
                continue
            speaker = _text(item.get("participante") or item.get("participant"), 60)
            text = _text(item.get("texto") or item.get("text"), 500)
            if speaker and text:
                lines.append({"participant": speaker, "text": text})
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
                "revelación) y que no repita algo que ya pasó antes."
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
            'Devolvé JSON: {"ok": true, "problemas": ["string"]}. Si no hay problemas, '
            '"problemas" va vacío y "ok" es true.'
        )
        data = chat_json(base, model, system, user, max_tokens=350, temperature=0.2)
        problems = [_text(item, 400) for item in (data.get("problemas") or []) if _text(item, 400)]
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
        lines: List[tuple] = []
        for scene in story.get("scenes") or []:
            for line in scene.get("lines") or []:
                text = _text(line.get("text"), 500)
                if text:
                    lines.append((text, str(line.get("voice") or "")))
        total = len(lines)
        try:
            if not lines:
                raise RuntimeError("La historia no tiene líneas para leer.")
            path = self.audio_path(story_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            # Se escribe a un archivo temporal, línea por línea: una historia
            # larga no se acumula entera en memoria ni pisa el audio anterior.
            partial = path.with_suffix(".part")
            gap = array("h", bytes(2 * max(0, int(AUDIO_RATE * AUDIO_GAP))))
            frames_written = 0
            try:
                with wave.open(str(partial), "wb") as output:
                    output.setnchannels(1)
                    output.setsampwidth(2)
                    output.setframerate(AUDIO_RATE)
                    for index, (text, voice) in enumerate(lines, start=1):
                        with self._lock:
                            self._audio.update(
                                {
                                    "line": index,
                                    "lines": total,
                                    "percent": int((index - 1) * 95 / total),
                                    "label": f"Sintetizando la línea {index} de {total}…",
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
                        "label": f"Audio listo: {seconds} s en {total} líneas.",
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
            items.append(
                {
                    "id": data.get("id") or file.stem,
                    "title": data.get("title") or file.stem,
                    "category_label": data.get("category_label") or "",
                    "created_at": data.get("created_at") or "",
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
