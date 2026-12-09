"""Local text-to-speech for the AI co-host: Kokoro-82M and Supertonic 3.

Both engines run through sherpa-onnx (CPU only, no cloud, no GPU). Models are
downloaded once into the app data folder and stay available offline, so the
sidecar stays small until the user turns the voice on.

Licences: Kokoro-82M is Apache 2.0. Supertonic 3 ships MIT runtime code with
OpenRAIL-M weights (commercial use allowed, with use-based restrictions and
attribution). Supertonic is pinned to sherpa-onnx < 2 because 2.x dropped the
espeak phonemizer Kokoro needs for Spanish.
"""
from __future__ import annotations

import asyncio
import shutil
import threading
import time
import urllib.request
import uuid
import wave
from array import array
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

try:
    from .settings import TTS_VOICES, normalize_tts
except ImportError:  # PyInstaller / direct script mode
    from core.logic.settings import TTS_VOICES, normalize_tts

SAMPLE_TEXT = "Hola, soy la voz del co-host. ¿Qué se cocina hoy en el LIVE?"


def _clip(text: Any, limit: int) -> str:
    """Corta en el final de una frase: cortar a mitad suena como un error."""
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    cut = clean[:limit]
    for mark in (". ", "! ", "? ", "… ", "; "):
        position = cut.rfind(mark)
        if position > limit * 0.4:
            return cut[: position + 1].strip()
    return cut.rsplit(" ", 1)[0].strip()

MODELS: Dict[str, Dict[str, Any]] = {
    "kokoro": {
        "label": "Kokoro-82M",
        "dir": "kokoro-multi-lang-v1_0",
        "url": (
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
            "kokoro-multi-lang-v1_0.tar.bz2"
        ),
        "size": 349886476,
        "license": "Apache 2.0",
        "sample_rate": 24000,
        "files": ("model.onnx", "voices.bin", "tokens.txt"),
        # Kokoro phones Spanish through the espeak data shipped with the model;
        # without it sherpa-onnx refuses the config, so treat it as required.
        "folders": ("espeak-ng-data",),
        "speakers": {"ef_dora": 28, "em_alex": 29, "em_santa": 30},
    },
    "supertonic": {
        "label": "Supertonic 3",
        "dir": "sherpa-onnx-supertonic-3-tts-int8-2026-05-11",
        "url": (
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
            "sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2"
        ),
        "size": 128774318,
        "license": "OpenRAIL-M (pesos) + MIT (código)",
        "sample_rate": 44100,
        "files": (
            "duration_predictor.int8.onnx",
            "text_encoder.int8.onnx",
            "vector_estimator.int8.onnx",
            "vocoder.int8.onnx",
            "tts.json",
            "unicode_indexer.bin",
            "voice.bin",
        ),
        "speakers": {f"F{i + 1}": i for i in range(5)}
        | {f"M{i + 1}": i + 5 for i in range(5)},
    },
}


class TTSService:
    """Synthesizes the AI replies on demand and keeps the last WAV files."""

    def __init__(self, models_dir: Path) -> None:
        self.models_dir = Path(models_dir)
        self.cache_dir = self.models_dir.parent / "audio"
        self.settings: Dict[str, Any] = normalize_tts({})
        self.last_error: Optional[str] = None
        self.last_at = 0.0
        self.last_ms = 0
        self._engine = None
        self._engine_name: Optional[str] = None
        self._load_lock = threading.Lock()
        self._download_lock = threading.Lock()
        self._download: Dict[str, Any] = self._empty_download()

    @staticmethod
    def _empty_download() -> Dict[str, Any]:
        return {
            "running": False,
            "engine": "",
            "status": "idle",
            "completed": 0,
            "total": 0,
            "percent": 0,
            "error": None,
            "started": 0.0,
            "updated": 0.0,
        }

    def update_settings(self, raw: Any) -> None:
        self.settings = normalize_tts(raw)

    # ------------------------------------------------------------- model files
    def model_dir(self, engine: str) -> Path:
        return self.models_dir / MODELS[engine]["dir"]

    def model_ready(self, engine: str) -> bool:
        folder = self.model_dir(engine)
        if not folder.is_dir():
            return False
        if not all((folder / name).exists() for name in MODELS[engine]["files"]):
            return False
        return all(
            (folder / name).is_dir() for name in MODELS[engine].get("folders", ())
        )

    @staticmethod
    def _runtime_available() -> bool:
        try:
            import sherpa_onnx  # noqa: F401
        except Exception:
            return False
        return True

    # ------------------------------------------------------------------ status
    def status(self) -> Dict[str, Any]:
        runtime = self._runtime_available()
        engines = {
            key: {
                "label": meta["label"],
                "ready": self.model_ready(key),
                "size": meta["size"],
                "license": meta["license"],
                "sample_rate": meta["sample_rate"],
                "voices": TTS_VOICES[key],
            }
            for key, meta in MODELS.items()
        }
        engine = self.settings["engine"]
        return {
            **self.settings,
            "runtime": runtime,
            "ready": runtime and engines[engine]["ready"],
            "engines": engines,
            "download": self.download_status(),
            "last_error": self.last_error,
            "last_at": self.last_at,
            "last_ms": self.last_ms,
        }

    # ---------------------------------------------------------------- download
    def download_status(self) -> Dict[str, Any]:
        with self._download_lock:
            return dict(self._download)

    def _set_download(self, **changes: Any) -> None:
        with self._download_lock:
            self._download.update(changes)
            self._download["updated"] = time.time()

    def start_download(self, engine: str) -> Dict[str, Any]:
        key = str(engine or "").strip().lower()
        if key not in MODELS:
            raise ValueError("Motor de voz desconocido")
        if not self._runtime_available():
            raise RuntimeError(
                "Falta el motor de voz sherpa-onnx en esta instalación del equipo."
            )
        with self._download_lock:
            if self._download.get("running"):
                return dict(self._download)
            self._download = {
                **self._empty_download(),
                "running": True,
                "engine": key,
                "status": "descargando",
                "total": MODELS[key]["size"],
                "started": time.time(),
            }
        self._download_thread = threading.Thread(
            target=self._download_worker, args=(key,), daemon=True
        )
        self._download_thread.start()
        return self.download_status()

    def _download_worker(self, engine: str) -> None:
        meta = MODELS[engine]
        self.models_dir.mkdir(parents=True, exist_ok=True)
        archive = self.models_dir / (meta["dir"] + ".tar.bz2")
        try:
            request = urllib.request.Request(
                meta["url"], headers={"User-Agent": "TikTokLiveDesktop"}
            )
            with urllib.request.urlopen(request, timeout=120) as response:
                total = int(response.headers.get("Content-Length") or meta["size"])
                done = 0
                with open(archive, "wb") as handle:
                    while chunk := response.read(256 * 1024):
                        handle.write(chunk)
                        done += len(chunk)
                        self._set_download(
                            completed=done,
                            total=total,
                            percent=min(99, int(done * 100 / total)),
                        )
            self._set_download(status="extrayendo", percent=99)
            shutil.rmtree(self.model_dir(engine), ignore_errors=True)
            shutil.unpack_archive(str(archive), str(self.models_dir))
            archive.unlink(missing_ok=True)
            if not self.model_ready(engine):
                raise RuntimeError("La descarga terminó pero faltan archivos del modelo.")
            self._set_download(running=False, status="listo", percent=100)
        except Exception as exc:
            archive.unlink(missing_ok=True)
            self._set_download(running=False, status="error", error=str(exc))

    # ----------------------------------------------------------------- engines
    def _engine_for(self, engine: str):
        if self._engine is not None and self._engine_name == engine:
            return self._engine
        with self._load_lock:
            if self._engine is None or self._engine_name != engine:
                import sherpa_onnx as so

                folder = self.model_dir(engine)
                if engine == "kokoro":
                    model = so.OfflineTtsKokoroModelConfig(
                        model=str(folder / "model.onnx"),
                        voices=str(folder / "voices.bin"),
                        tokens=str(folder / "tokens.txt"),
                        data_dir=str(folder / "espeak-ng-data"),
                        lexicon=next(
                            (
                                str(folder / name)
                                for name in ("lexicon-us-en.txt", "lexicon-usen.txt")
                                if (folder / name).exists()
                            ),
                            "",
                        ),
                    )
                else:
                    model = so.OfflineTtsSupertonicModelConfig(
                        duration_predictor=str(folder / "duration_predictor.int8.onnx"),
                        text_encoder=str(folder / "text_encoder.int8.onnx"),
                        vector_estimator=str(folder / "vector_estimator.int8.onnx"),
                        vocoder=str(folder / "vocoder.int8.onnx"),
                        tts_json=str(folder / "tts.json"),
                        unicode_indexer=str(folder / "unicode_indexer.bin"),
                        voice_style=str(folder / "voice.bin"),
                    )
                config = so.OfflineTtsConfig(
                    model=so.OfflineTtsModelConfig(
                        **{engine: model}, num_threads=2, provider="cpu"
                    )
                )
                if not config.validate():
                    raise RuntimeError("El modelo de voz no es válido o está incompleto.")
                self._engine = so.OfflineTts(config)
                self._engine_name = engine
            return self._engine

    @staticmethod
    def _generation(engine: str, conf: Dict[str, Any]):
        import sherpa_onnx as so

        gen = so.GenerationConfig()
        gen.sid = int(MODELS[engine]["speakers"].get(conf["voice"], 0))
        gen.speed = float(conf["speed"])
        if engine == "supertonic":
            gen.num_steps = 8
            gen.extra["lang"] = conf["lang"] or "es"
        return gen

    def _write_wav(self, samples, rate: int, engine: str) -> Path:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        for old in self.cache_dir.glob("*.wav"):
            if time.time() - old.stat().st_mtime > 600:
                old.unlink(missing_ok=True)
        path = self.cache_dir / f"{uuid.uuid4().hex}.wav"
        pcm = array(
            "h", (max(-32767, min(32767, int(value * 32767))) for value in samples)
        )
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate or MODELS[engine]["sample_rate"])
            handle.writeframes(pcm.tobytes())
        return path

    def _synthesize(self, text: str, conf: Dict[str, Any]) -> Tuple[Path, str]:
        engine = conf["engine"]
        if not self.model_ready(engine):
            raise RuntimeError(
                f"El modelo de {MODELS[engine]['label']} todavía no está descargado."
            )
        audio = self._engine_for(engine).generate(
            text, self._generation(engine, conf)
        )
        if not audio.samples:
            raise RuntimeError("El motor de voz devolvió audio vacío.")
        return self._write_wav(audio.samples, int(audio.sample_rate), engine), engine

    def synthesize_file(self, text: str, raw_tts: Any = None) -> Path:
        """Synchronous synthesis for background jobs (story audio, exports)."""
        conf = normalize_tts(raw_tts if isinstance(raw_tts, dict) else self.settings)
        # Un párrafo entero puede pasar los 600 caracteres: cortarlo perdería el
        # final de la escena, así que el límite es más alto y respeta la frase.
        clean = _clip(text, 1600)
        if not clean:
            raise RuntimeError("La línea está vacía.")
        path, _ = self._synthesize(clean, conf)
        return path

    async def speak(
        self, text: str, conf: Optional[Dict[str, Any]] = None, force: bool = False
    ) -> Optional[Dict[str, Any]]:
        """Synthesize a reply; returns the relative URL clients can play."""
        conf = conf or self.settings
        clean = " ".join(str(text or "").split())[:600]
        if not clean or (not force and not conf["enabled"]):
            return None
        if not self._runtime_available():
            self.last_error = "Falta sherpa-onnx en esta instalación."
            return None
        started = time.time()
        try:
            path, engine = await asyncio.to_thread(self._synthesize, clean, conf)
        except Exception as exc:
            self.last_error = str(exc)
            self.last_at = time.time()
            print(f"[tts] synthesis error: {exc}")
            return None
        self.last_error = None
        self.last_at = time.time()
        self.last_ms = int((time.time() - started) * 1000)
        return {
            "url": f"/api/tts/audio/{path.name}",
            "engine": engine,
            "voice": conf["voice"],
            "ms": self.last_ms,
        }

    async def test(self, raw_tts: Any = None, text: Optional[str] = None) -> Dict[str, Any]:
        conf = normalize_tts(raw_tts if isinstance(raw_tts, dict) else self.settings)
        result = await self.speak(text or SAMPLE_TEXT, conf, force=True)
        if not result:
            raise RuntimeError(self.last_error or "No se pudo generar la voz.")
        return result
