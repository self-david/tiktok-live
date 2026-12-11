"""Download the local Supertonic voice model (about 400 MB) with progress.

The Town engine uses the model from %APPDATA%/TikTokLiveDesktop/models/supertonic.
This class downloads it once, before the first render, and reports how far it is.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional

MODEL_NAME = "supertonic-3"
ONNX_FILES = ("duration_predictor.onnx", "text_encoder.onnx", "vector_estimator.onnx", "vocoder.onnx")
EXPECTED_BYTES = 400 * 1024 * 1024


def default_model_dir() -> Path:
    """The one place that decides where the local voice model lives."""
    base = os.getenv("APPDATA") or str(Path.home())
    return Path(base) / "TikTokLiveDesktop" / "models" / "supertonic"


def is_ready(model_dir: Optional[Path] = None) -> bool:
    """True when every ONNX file of the model is on disk (default folder when none is given)."""
    onnx = (Path(model_dir) if model_dir else default_model_dir()) / "onnx"
    return all((onnx / name).exists() for name in ONNX_FILES)


def _dir_size(path: Path) -> int:
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total


class SupertonicModel:
    def __init__(self, model_dir: Optional[Path] = None) -> None:
        self.dir = Path(model_dir) if model_dir else default_model_dir()
        self._lock = threading.Lock()
        self._state: Dict[str, Any] = {"running": False, "percent": 0, "bytes": 0, "done": False, "error": None}

    def ready(self) -> bool:
        return is_ready(self.dir)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            state = dict(self._state)
        state["ready"] = self.ready()
        state["dir"] = str(self.dir)
        return state

    def start(self) -> Dict[str, Any]:
        """Start the download in a thread. Safe to call twice: the second call returns at once."""
        if self.ready():
            return self.status()
        with self._lock:
            already_running = self._state["running"]
            if not already_running:
                self._state = {"running": True, "percent": 0, "bytes": 0, "done": False, "error": None}
        # Never call status() while holding the lock: it takes the same lock again and hangs.
        if not already_running:
            threading.Thread(target=self._run, name="supertonic-download", daemon=True).start()
        return self.status()

    def _set(self, **values: Any) -> None:
        with self._lock:
            self._state.update(values)

    def _run(self) -> None:
        temp = self.dir.parent / ("." + self.dir.name + ".tmp")
        stop = threading.Event()

        def watch() -> None:
            # huggingface_hub writes into a temporary folder first, so count both.
            while not stop.wait(0.5):
                size = _dir_size(self.dir) + _dir_size(temp)
                self._set(bytes=size, percent=min(95, int(size * 100 / EXPECTED_BYTES)))

        watcher = threading.Thread(target=watch, name="supertonic-download-progress", daemon=True)
        watcher.start()
        try:
            from supertonic.loader import download_model

            download_model(self.dir, MODEL_NAME)
            if not self.ready():
                raise RuntimeError("La descarga terminó pero faltan archivos del modelo.")
            self._set(running=False, done=True, percent=100)
        except Exception as exc:  # noqa: BLE001  (the app shows the message)
            self._set(running=False, done=False, percent=0, error=str(exc)[:300])
        finally:
            stop.set()
            watcher.join(timeout=2)
