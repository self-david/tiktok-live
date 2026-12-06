"""Entry point: runs the server (and optionally a TikTok adapter)."""
from __future__ import annotations

import argparse
import asyncio
import os
import socket
import sys

# Make sibling imports work when run as a script
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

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

    # Wait for server to be ready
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
