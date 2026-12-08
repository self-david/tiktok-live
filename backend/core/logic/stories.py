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
MAX_SCENES = 8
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


def _slug(text: str, limit: int = 36) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return clean[:limit] or "historia"


def _text(value: Any, limit: int = 600) -> str:
    return " ".join(str(value or "").split())[:limit]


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
        state["model"] = self.default_model(installed)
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

    def _log(self, agent: str, text: str, percent: Optional[int] = None) -> None:
        with self._lock:
            log = (self._state["log"] + [{"at": time.time(), "agent": agent, "text": text}])[-40:]
            self._state["log"] = log
            self._state["step"] = agent
            self._state["label"] = text
            if percent is not None:
                self._state["percent"] = max(0, min(99, int(percent)))

    # --------------------------------------------------------------- requests
    def _request(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        description = _text(payload.get("description"), 1200)
        prompt = _text(payload.get("prompt"), 1200)
        if not description and not prompt:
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
        return {
            "title": _text(payload.get("title"), 120),
            "description": description,
            "prompt": prompt,
            "category": category,
            "participants": participants,
            "scenes": max(1, min(MAX_SCENES, scenes)),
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

    def _ask(self, agent: str, what: str, call):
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
                )
                time.sleep(1.0)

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
            "personaje.\n"
            "Devolvé JSON con esta forma exacta:\n"
            '{"titulo": "string", "premisa": "string", '
            '"personajes": [{"nombre": "string", "rol": "protagonista|antagonista|secundario", "descripcion": "string"}], '
            '"escenas": [{"numero": 1, "titulo": "string", "objetivo": "string"}]}'
        )
        data = chat_json(base, model, system, user, max_tokens=1000, temperature=0.85)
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
    ) -> Dict[str, Any]:
        category = self.category(request["category"])
        system = (
            "Sos el guionista de un canal de narración en español rioplatense. "
            "Escribís prosa para ser leída en voz alta y devolvés sólo el JSON pedido.\n"
            f"Categoría: {category['label']}. {category['brief']} {category['prompt']}"
        )
        revision = ""
        if problems:
            revision = (
                "\nLa versión anterior tenía estos problemas; corregilos:\n"
                + "\n".join(f"- {item}" for item in problems[:8])
                + "\n"
            )
            if previous and previous.get("lines"):
                revision += (
                    "\nVersión anterior de la escena:\n"
                    + json.dumps(previous.get("lines"), ensure_ascii=False)[:2000]
                    + "\n"
                )
        user = (
            f"Historia: {outline['titulo']}\nPremisa: {outline['premisa']}\n\n"
            f"Personajes: {json.dumps(outline['personajes'], ensure_ascii=False)[:1200]}\n\n"
            f"Escena {scene.get('numero', 1)}: {_text(scene.get('titulo'), 160)}. "
            f"Objetivo: {_text(scene.get('objetivo'), 300)}\n\n"
            "Participantes que deben hablar (usá estos nombres exactos):\n"
            f"{_cast_block(request['participants'])}\n"
            f"{revision}\n"
            "Escribí entre 8 y 16 líneas alternando narrador y personajes. Cada línea "
            "es una sola intervención, de hasta 400 caracteres, sin acotaciones "
            "técnicas ni encabezados.\n"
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

    def _review(
        self,
        kind: str,
        request: Dict[str, Any],
        outline: Dict[str, Any],
        scene: Dict[str, Any],
        base: str,
        model: str,
    ) -> Dict[str, Any]:
        if kind == "narrativa":
            system = (
                "Sos el editor de continuidad de un canal de narrativa. Revisás una "
                "escena contra la premisa y devolvés sólo el JSON pedido."
            )
            focus = (
                "Buscá incoherencias con la premisa, cabos sueltos, cambios de "
                "escenario sin transición, repeticiones y un final de escena que no "
                "empuje la historia."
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
    ) -> Dict[str, Any]:
        """A failed review keeps the scene; it must not end the story."""
        agent = "critico" if kind == "narrativa" else "personajes"
        try:
            return self._ask(
                agent,
                f"La revisión de {kind} no respondió bien.",
                lambda: self._review(kind, request, outline, scene, base, model),
            )
        except Exception as exc:
            self._log(agent, f"Se salteó la revisión de {kind}: {_text(exc, 160)}")
            return {"ok": True, "problems": []}

    def _run(self, request: Dict[str, Any]) -> None:
        started = time.time()
        base = self.base_url()
        model = request["model"] or self.default_model()
        story_id = None
        try:
            if not model:
                raise RuntimeError("Elegí un modelo de Ollama para generar la historia.")
            total = max(1, 1 + request["scenes"] * 4)
            done = 0

            def bump(agent: str, text: str) -> None:
                nonlocal done
                done += 1
                self._log(agent, text, int(done * 95 / total))

            self._log("arquitecto", "Armando premisa, personajes y escenas…", 2)
            outline = self._ask(
                "arquitecto",
                "El arquitecto no pudo cerrar el esqueleto.",
                lambda: self._outline(request, base, model),
            )
            if len(outline["escenas"]) < request["scenes"]:
                self._log(
                    "arquitecto",
                    f"Devolvió {len(outline['escenas'])} de {request['scenes']} escenas; se pide de nuevo…",
                )
                try:
                    retry = self._ask(
                        "arquitecto",
                        "El arquitecto no completó las escenas que faltaban.",
                        lambda: self._outline(request, base, model, strict=True),
                    )
                except Exception:
                    retry = None
                if retry and len(retry["escenas"]) > len(outline["escenas"]):
                    outline = retry
                self._log("arquitecto", f"Quedaron {len(outline['escenas'])} escenas.")
            title = request["title"] or outline["titulo"] or "Historia sin título"
            bump("arquitecto", f"Esqueleto listo: {len(outline['escenas'])} escenas.")

            scenes: List[Dict[str, Any]] = []
            total_scenes = len(outline["escenas"])
            for index, raw_scene in enumerate(outline["escenas"], start=1):
                scene_ref = dict(raw_scene)
                scene_ref.setdefault("numero", index)
                scene_title = _text(scene_ref.get("titulo"), 80) or f"escena {index}"
                self._log(
                    "guionista",
                    f"Escribiendo la escena {index} de {total_scenes} ({scene_title})…",
                )
                try:
                    scene = self._ask(
                        "guionista",
                        f"El guionista no cerró la escena {index}.",
                        lambda: self._scene_lines(request, outline, scene_ref, base, model),
                    )
                except Exception as exc:
                    self._log(
                        "guionista",
                        f"La escena {index} quedó afuera tras los reintentos: {_text(exc, 160)}",
                    )
                    bump("guionista", f"Escena {index} salteada.")
                    continue
                bump("guionista", f"Escena {index}: {len(scene['lines'])} líneas.")

                narrative = self._review_safe(
                    "narrativa", request, outline, scene, base, model
                )
                characters = self._review_safe(
                    "personajes", request, outline, scene, base, model
                )
                bump(
                    "critico",
                    f"Escena {index}: {len(narrative['problems'])} problemas de narrativa.",
                )
                bump(
                    "personajes",
                    f"Escena {index}: {len(characters['problems'])} problemas de personajes.",
                )

                problems = narrative["problems"] + characters["problems"]
                review = {
                    "narrative": narrative["problems"],
                    "characters": characters["problems"],
                }
                scene["review"] = review
                if not problems:
                    bump("editor", f"Escena {index} sin cambios.")
                else:
                    self._log("editor", f"Corrigiendo la escena {index}…")
                    try:
                        fixed = self._ask(
                            "editor",
                            f"El editor no cerró la escena {index}.",
                            lambda: self._scene_lines(
                                request, outline, scene_ref, base, model,
                                problems=problems, previous=scene,
                            ),
                        )
                    except Exception as exc:
                        self._log(
                            "editor",
                            f"La escena {index} se queda como estaba: {_text(exc, 160)}",
                        )
                        fixed = {"revised": False}
                    review["edited"] = fixed.get("revised") is not False
                    if review["edited"]:
                        fixed["review"] = review
                        scene = fixed
                        bump("editor", f"Escena {index} reescrita.")
                    else:
                        bump(
                            "editor",
                            f"Escena {index}: la corrección vino vacía, se mantiene la original.",
                        )
                scenes.append(scene)

            if not scenes:
                raise RuntimeError(
                    "Ninguna escena se pudo escribir después de los reintentos. "
                    "Probá con otra descripción o con un modelo más grande."
                )
            story = self._assemble(request, outline, title, scenes, model, started)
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
        model: str,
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
            "model": model,
            "created_at": stamp.isoformat(timespec="seconds"),
            "stats": {
                "scenes": len(scenes),
                "lines": lines_total,
                "words": words,
                "seconds": round(time.time() - started, 1),
            },
        }

    # ------------------------------------------------------------------ audio
    @staticmethod
    def _engine_for(voice: str) -> str:
        for engine, voices in TTS_VOICES.items():
            if voice in voices:
                return engine
        return "kokoro"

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
