"""Story creator: a small agent pipeline over the local Ollama model.

A story is built from a description, a starting prompt, a category and the
participants (the voices that will read it). Each step is a separate agent:

    arquitecto -> premise, characters and scenes
    guionista  -> the lines of one scene, cast to the participants
    critico    -> narrative problems found in that scene
    personajes -> per-character consistency problems
    editor     -> rewrites only the scenes that got problems (one pass)

The result is saved as JSON in %APPDATA%/TikTokLiveDesktop/stories/<id>.json so
it can be played later. Nothing is rendered or synthesized here.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

CATEGORIES: Dict[str, Dict[str, str]] = {
    "terror": {
        "label": "Terror",
        "brief": (
            "Historia de terror en primera persona, con tensión creciente, detalles "
            "sensoriales y un final inquietante. Sin gore explícito."
        ),
    },
    "reddit": {
        "label": "Historias de Reddit",
        "brief": (
            "Relato en primera persona con formato de Reddit (r/HistoriasDeReddit), "
            "confesional y honesto, con un giro final del estilo «¿y si el culpable soy yo?»."
        ),
    },
    "misterio": {
        "label": "Misterio / policial",
        "brief": (
            "Misterio con pistas sembradas desde el principio y una revelación final "
            "que cierra todos los cabos."
        ),
    },
    "leyenda": {
        "label": "Leyenda urbana",
        "brief": (
            "Leyenda urbana contada como si fuera real, con un testigo y un detalle "
            "imposible de explicar."
        ),
    },
}

DEFAULT_SCENES = 4
MAX_SCENES = 8
MAX_PARTICIPANTS = 8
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


def _loads(raw: str) -> Dict[str, Any]:
    """Parse the model answer, tolerating ```json fences and stray prose."""
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise RuntimeError("El modelo no devolvió un objeto JSON.")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"El modelo devolvió un JSON roto: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError("El modelo no devolvió un objeto JSON.")
    return data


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


def _names(participants: List[Dict[str, str]]) -> str:
    return ", ".join(item["name"] for item in participants)


class StoryService:
    """Runs the agent pipeline in a thread and stores the finished stories."""

    def __init__(self, stories_dir: Path, ai: Any) -> None:
        self.dir = Path(stories_dir)
        self.ai = ai
        self._lock = threading.Lock()
        self._state: Dict[str, Any] = self._empty_state()

    @staticmethod
    def _empty_state() -> Dict[str, Any]:
        return {
            "running": False,
            "step": "",
            "label": "",
            "percent": 0,
            "title": "",
            "story_id": None,
            "error": None,
            "log": [],
            "started": 0.0,
            "updated": 0.0,
        }

    # ------------------------------------------------------------------ status
    def status(self) -> Dict[str, Any]:
        with self._lock:
            state = {**self._state, "log": list(self._state["log"])}
        state["categories"] = [
            {"id": key, **meta} for key, meta in CATEGORIES.items()
        ]
        state["dir"] = str(self.dir)
        state["count"] = len(self.list())
        installed = self.installed_models()
        state["models"] = installed
        state["model"] = self.default_model(installed)
        return state

    # ------------------------------------------------------------------ models
    def installed_models(self) -> List[str]:
        url = self._cfg()["base_url"] + "/api/tags"
        try:
            with urllib.request.urlopen(url, timeout=4) as response:
                data = json.loads(response.read().decode("utf-8"))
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
            self._state["log"].append(
                {"at": time.time(), "agent": agent, "text": text}
            )
            self._state["log"] = self._state["log"][-40:]
            self._state["step"] = agent
            self._state["label"] = text
            if percent is not None:
                self._state["percent"] = max(0, min(99, int(percent)))
            self._state["updated"] = time.time()

    # ---------------------------------------------------------------- requests
    def _request(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        description = _text(payload.get("description"), 1200)
        prompt = _text(payload.get("prompt"), 1200)
        if not description and not prompt:
            raise ValueError("Escribí una descripción o un prompt inicial.")
        category = str(payload.get("category") or "terror").strip().lower()
        if category not in CATEGORIES:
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
        scenes = max(1, min(MAX_SCENES, scenes))
        return {
            "title": _text(payload.get("title"), 120),
            "description": description,
            "prompt": prompt,
            "category": category,
            "participants": participants,
            "scenes": scenes,
            "model": _text(payload.get("model"), 120),
        }

    def start(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        request = self._request(payload)
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Ya hay una historia generándose. Esperá a que termine.")
            self._state = {
                **self._empty_state(),
                "running": True,
                "title": request["title"] or request["description"][:60],
                "started": time.time(),
                "updated": time.time(),
            }
        threading.Thread(target=self._run, args=(request,), daemon=True).start()
        return self.status()

    # ------------------------------------------------------------------- model
    def _cfg(self, model: str = "") -> Dict[str, Any]:
        base = str(self.ai.settings.get("base_url") or "http://127.0.0.1:11434")
        return {
            "base_url": base.rstrip("/"),
            "model": model or str(self.ai.settings.get("model") or ""),
            "temperature": 0.85,
            "max_tokens": 1600,
            "timeout": 600.0,
        }

    @staticmethod
    def _post(url: str, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        for attempt in (1, 2):
            request = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    body = json.loads(exc.read().decode("utf-8"))
                    detail = str(body.get("error") or "")
                except Exception:
                    detail = ""
                # Modelos sin soporte de razonamiento rechazan `think`.
                if attempt == 1 and "think" in payload and "think" in detail.lower():
                    payload.pop("think", None)
                    continue
                raise RuntimeError(
                    f"Ollama respondió {exc.code}: {detail or exc.reason}"
                ) from exc
            except urllib.error.URLError as exc:
                raise RuntimeError(f"No se pudo conectar con Ollama: {exc.reason}") from exc
        raise RuntimeError("Ollama no respondió.")

    def _chat_json(
        self,
        system: str,
        user: str,
        cfg: Dict[str, Any],
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
    ) -> Dict[str, Any]:
        payload = {
            "model": cfg["model"],
            "stream": False,
            "format": "json",
            "think": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": {
                "temperature": cfg["temperature"] if temperature is None else temperature,
                "num_predict": max_tokens or cfg["max_tokens"],
            },
        }
        raw = self._post(cfg["base_url"] + "/api/chat", payload, cfg["timeout"])
        message = raw.get("message") or {}
        content = message.get("content") if isinstance(message, dict) else ""
        return _loads(str(content or ""))

    # ----------------------------------------------------------------- pipeline
    def _outline(
        self, request: Dict[str, Any], cfg: Dict[str, Any], strict: bool = False
    ) -> Dict[str, Any]:
        category = CATEGORIES[request["category"]]
        system = (
            "Sos el arquitecto de historias de un canal de narración en español. "
            "Devolvés únicamente el JSON pedido, sin explicaciones ni markdown."
        )
        user = (
            f"Categoría: {category['label']}. {category['brief']}\n\n"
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
        data = self._chat_json(system, user, cfg, max_tokens=1000)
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
        cfg: Dict[str, Any],
        problems: Optional[List[str]] = None,
        previous: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        system = (
            "Sos el guionista de un canal de narración en español rioplatense. "
            "Escribís prosa para ser leída en voz alta y devolvés sólo el JSON pedido."
        )
        revision = ""
        if problems:
            revision = (
                "\nLa versión anterior tenía estos problemas; corregilos:\n"
                + "\n".join(f"- {item}" for item in problems[:8])
                + "\n"
            )
            if previous and previous.get("lineas"):
                revision += (
                    "\nVersión anterior de la escena:\n"
                    + json.dumps(previous.get("lineas"), ensure_ascii=False)[:2000]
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
        data = self._chat_json(system, user, cfg, max_tokens=1400, temperature=0.8)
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
        cfg: Dict[str, Any],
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
        user = (
            f"Premisa: {outline['premisa']}\n"
            f"Personajes: {json.dumps(outline['personajes'], ensure_ascii=False)[:1200]}\n"
            f"Participantes: {_names(request['participants'])}\n\n"
            f"Escena {scene['number']} «{scene['title']}»:\n"
            + "\n".join(f"{line['participant']}: {line['text']}" for line in scene["lines"])[:3500]
            + f"\n\n{focus}\n"
            'Devolvé JSON: {"ok": true, "problemas": ["string"]}. Si no hay problemas, '
            '"problemas" va vacío y "ok" es true.'
        )
        data = self._chat_json(system, user, cfg, max_tokens=350, temperature=0.2)
        problems = [_text(item, 400) for item in (data.get("problemas") or []) if _text(item, 400)]
        return {
            "ok": bool(data.get("ok", not problems)) and not problems,
            "problems": problems[:8],
        }

    def _run(self, request: Dict[str, Any]) -> None:
        started = time.time()
        cfg = self._cfg(request["model"] or self.default_model())
        story_id = None
        try:
            if not cfg["model"]:
                raise RuntimeError("Elegí un modelo de Ollama para generar la historia.")
            total = max(1, 1 + request["scenes"] * 4)
            done = 0

            def bump(agent: str, text: str) -> None:
                nonlocal done
                done += 1
                self._log(agent, text, int(done * 95 / total))

            self._log("arquitecto", "Armando premisa, personajes y escenas…", 2)
            outline = self._outline(request, cfg)
            if len(outline["escenas"]) < request["scenes"]:
                self._log(
                    "arquitecto",
                    f"Devolvió {len(outline['escenas'])} de {request['scenes']} escenas; se pide de nuevo…",
                )
                retry = self._outline(request, cfg, strict=True)
                if len(retry["escenas"]) > len(outline["escenas"]):
                    outline = retry
                self._log("arquitecto", f"Quedaron {len(outline['escenas'])} escenas.")
            title = request["title"] or outline["titulo"] or "Historia sin título"
            bump("arquitecto", f"Esqueleto listo: {len(outline['escenas'])} escenas.")

            scenes: List[Dict[str, Any]] = []
            for index, raw_scene in enumerate(outline["escenas"], start=1):
                scene_ref = dict(raw_scene)
                scene_ref.setdefault("numero", index)
                self._log("guionista", f"Escribiendo la escena {index}…")
                scene = self._scene_lines(request, outline, scene_ref, cfg)
                bump("guionista", f"Escena {index}: {len(scene['lines'])} líneas.")

                narrative = self._review("narrativa", request, outline, scene, cfg)
                bump(
                    "critico",
                    f"Escena {index}: {len(narrative['problems'])} problemas de narrativa.",
                )
                characters = self._review("personajes", request, outline, scene, cfg)
                bump(
                    "personajes",
                    f"Escena {index}: {len(characters['problems'])} problemas de personajes.",
                )

                problems = narrative["problems"] + characters["problems"]
                scene["review"] = {
                    "narrative": narrative["problems"],
                    "characters": characters["problems"],
                }
                if problems:
                    self._log("editor", f"Corrigiendo la escena {index}…")
                    fixed = self._scene_lines(
                        request, outline, scene_ref, cfg, problems=problems, previous=scene
                    )
                    review = {
                        "narrative": narrative["problems"],
                        "characters": characters["problems"],
                        "edited": fixed.get("revised") is not False,
                    }
                    if review["edited"]:
                        fixed["review"] = review
                        scene = fixed
                        bump("editor", f"Escena {index} reescrita.")
                    else:
                        scene["review"] = review
                        bump(
                            "editor",
                            f"Escena {index}: la corrección vino vacía, se mantiene la original.",
                        )
                else:
                    bump("editor", f"Escena {index} sin cambios.")
                scenes.append(scene)

            story = self._assemble(request, outline, title, scenes, cfg, started)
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
                        "updated": time.time(),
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
                        "updated": time.time(),
                    }
                )

    def _assemble(
        self,
        request: Dict[str, Any],
        outline: Dict[str, Any],
        title: str,
        scenes: List[Dict[str, Any]],
        cfg: Dict[str, Any],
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
        story = {
            "version": 1,
            "id": "",
            "title": title,
            "category": request["category"],
            "category_label": CATEGORIES[request["category"]]["label"],
            "description": request["description"],
            "prompt": request["prompt"],
            "premise": outline["premisa"],
            "characters": outline["personajes"],
            "participants": request["participants"],
            "scenes": scenes,
            "model": cfg["model"],
            "created_at": stamp.isoformat(timespec="seconds"),
            "stats": {
                "scenes": len(scenes),
                "lines": lines_total,
                "words": words,
                "seconds": round(time.time() - started, 1),
            },
        }
        story["id"] = (
            f"{stamp.strftime('%Y%m%d-%H%M%S')}-{_slug(title)}"
        )
        return story

    # ------------------------------------------------------------------ storage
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
            items.append(
                {
                    "id": data.get("id") or file.stem,
                    "title": data.get("title") or file.stem,
                    "category_label": data.get("category_label")
                    or CATEGORIES.get(str(data.get("category")), {}).get("label", ""),
                    "created_at": data.get("created_at") or "",
                    "scenes": stats.get("scenes") or len(data.get("scenes") or []),
                    "lines": stats.get("lines") or 0,
                    "words": stats.get("words") or 0,
                    "file": file.name,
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
