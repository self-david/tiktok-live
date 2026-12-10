"""Entry point: runs the server (and optionally a TikTok adapter).

Frozen note: when the first argument is a .py script ending in make_video.py
(the bundled town engine), dispatch to it instead of starting the server.
This lets the installed sidecar run the Town renderer without a second Python.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import runpy
import socket
import sys

# Make sibling imports work when run as a script
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))


def _town_root_for(script: "Path") -> "Path | None":
    resolved = script.resolve()
    for parent in (resolved.parent, *resolved.parents):
        if (parent / "make_video.py").exists():
            return parent
    return None


def _dispatch_town() -> bool:
    """Run any bundled town-engine .py script when invoked via sys.executable."""
    if len(sys.argv) < 2 or not sys.argv[1].lower().endswith(".py"):
        return False
    from pathlib import Path

    script_path = Path(sys.argv[1])
    if not script_path.exists():
        return False
    town_root = _town_root_for(script_path)
    if town_root is None:
        return False
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    script_dir = str(script_path.resolve().parent)
    root_str = str(town_root)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    sys.argv = [str(script_path)] + sys.argv[2:]
    try:
        runpy.run_path(str(script_path), run_name="__main__")
    except SystemExit:
        raise
    except Exception:
        import traceback

        if sys.stderr is not None:
            traceback.print_exc()
        raise SystemExit(1)
    return True


if __name__ == "__main__" and _dispatch_town():
    raise SystemExit(0)

import uvicorn

try:
    from .server import app, bus, _stop_adapter, active_adapter
except ImportError:
    from server import app, bus, _stop_adapter, active_adapter
try:
    from .core.adapters.tiktok import TikTokAdapter
except ImportError:
    from core.adapters.tiktok import TikTokAdapter


def find_free_port(host: str, start: int, attempts: int = 20) -> int:
    """Return the first free TCP port starting at `start`.

    If `start` is already in use, walk upwards until a free one is found so
    the engine can start without manual intervention.
    """
    for offset in range(attempts):
        port = start + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, port))
            except OSError:
                continue
        return port
    raise RuntimeError(f"no free port found in range {start}-{start + attempts - 1}")


async def main() -> None:
    parser = argparse.ArgumentParser(description="TikTok LIVE bot")
    parser.add_argument("--user", help="TikTok unique id, e.g. @tu_usuario", default=os.getenv("TIKTOK_USER"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--demo", action="store_true", help="Start the emulator automatically")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Bind exactly to --port (no fallback). Used by the Tauri sidecar.",
    )
    args = parser.parse_args()

    if args.strict:
        port = args.port
    else:
        port = find_free_port(args.host, args.port)
        if port != args.port:
            print(f"[bot] port {args.port} was busy; using {port} instead")

    config = uvicorn.Config(app, host=args.host, port=port, log_level="info")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())

    while not server.started:
        await asyncio.sleep(0.1)

    if args.user:
        adapter = TikTokAdapter(bus=bus, unique_id=args.user)
        task = asyncio.create_task(adapter.run())
        active_adapter["obj"] = adapter
        active_adapter["task"] = task
        active_adapter["demo"] = False
        active_adapter["user"] = adapter.unique_id
        print(f"[bot] TikTok adapter started for {args.user}")
    elif args.demo:
        try:
            from .server import _start_demo
        except ImportError:
            from server import _start_demo

        await _start_demo()
        print("[bot] demo adapter started")

    print(f"[bot] ENGINE_PORT={port}", flush=True)
    print(f"[bot] open http://{args.host}:{port}", flush=True)
    try:
        await server_task
    finally:
        await _stop_adapter()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[bot] stopped")
