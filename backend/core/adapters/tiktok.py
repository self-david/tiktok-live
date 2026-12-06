"""TikTok LIVE adapter using TikTokLive (optional dependency)."""
from __future__ import annotations

import asyncio
import os
from typing import Any, Optional

from ..events import Event, User

try:
    from TikTokLive import TikTokLiveClient
    from TikTokLive.client.web.web_settings import WebDefaults
    from TikTokLive.events import (
        GiftEvent,
        CommentEvent,
        LikeEvent,
        FollowEvent,
        JoinEvent,
        LiveEndEvent,
        ConnectEvent,
        DisconnectEvent,
    )
    from TikTokLive.client.errors import (
        UserOfflineError,
        UserNotFoundError,
        SignatureRateLimitError,
        SignAPIError,
    )

    TIKTOK_AVAILABLE = True
except Exception:  # pragma: no cover - optional dependency
    TIKTOK_AVAILABLE = False

try:  # only needed to label network drops nicely
    from websockets.exceptions import ConnectionClosedError
except Exception:  # pragma: no cover
    ConnectionClosedError = None  # type: ignore[assignment]


def _avatar(user: Any) -> Optional[str]:
    """First avatar URL exposed by a TikTok user object."""
    for source in (
        getattr(user, "avatar_thumb", None),
        getattr(user, "avatar_medium", None),
        getattr(user, "profile_picture_urls", None),
    ):
        urls = getattr(source, "url_list", None) or source
        if isinstance(urls, str) and urls:
            return urls
        if isinstance(urls, (list, tuple)) and urls:
            return str(urls[0])
    return None


def _user(event_user: Any) -> User:
    uid = str(
        getattr(event_user, "unique_id", None)
        or getattr(event_user, "id", None)
        or "unknown"
    )
    nick = getattr(event_user, "nickname", None) or uid
    return User(id=uid, nickname=nick, avatar=_avatar(event_user))


class TikTokAdapter:
    """Keeps one TikTok LIVE connection alive and publishes normalized events.

    States: ``idle`` → ``connecting`` → ``connected`` → ``ended`` / ``offline``
    / ``error`` / ``stopped``.
    """

    def __init__(self, bus, unique_id: str, sign_api_key: str | None = None) -> None:
        self.bus = bus
        self.unique_id = str(unique_id).strip().lstrip("@")
        self.sign_api_key = (
            (sign_api_key or "").strip()
            or os.getenv("SIGN_API_KEY")
            or os.getenv("TIKTOK_SIGN_API_KEY")
            or None
        )
        self.state = "idle"
        self.connected = False
        self.last_error: Optional[str] = None
        self.room_id: Optional[int] = None
        self._running = False
        self._client: Any = None
        self._task: Optional[asyncio.Task] = None

    # -------------------------------------------------------------- life cycle
    async def run(self) -> None:
        if not TIKTOK_AVAILABLE:
            self.state = "error"
            self.last_error = "TikTokLive no está instalado en el motor"
            print("[tiktok] TikTokLive not installed; adapter disabled.")
            return

        self._running = True
        self._apply_sign_key()

        delay = 0.0
        while self._running:
            if delay:
                await self._sleep(delay)
                if not self._running:
                    break
            try:
                await self._connect_once()
                break  # closed cleanly: stream ended or paused out
            except asyncio.CancelledError:
                raise
            except UserOfflineError:
                self._fail("offline", "El usuario no está transmitiendo en vivo")
                break
            except UserNotFoundError:
                self._fail("error", "Usuario de TikTok no encontrado")
                break
            except SignatureRateLimitError as exc:
                retry = getattr(exc, "retry_after", None)
                try:
                    retry = float(retry) if retry is not None else 30.0
                except (TypeError, ValueError):
                    retry = 30.0
                retry = max(5.0, min(retry, 120.0))
                self._fail(
                    "error",
                    f"Límite de firma alcanzado. Reintentando en {retry:.0f}s",
                )
                delay = retry
            except SignAPIError as exc:
                self._fail("error", f"Error de firma: {exc}")
                delay = 15.0
            except Exception as exc:  # noqa: BLE001 - surface any connection problem
                dropped = ConnectionClosedError is not None and isinstance(
                    exc, ConnectionClosedError
                )
                self._fail(
                    "error",
                    "Se perdió la conexión con TikTok"
                    if dropped
                    else (str(exc) or exc.__class__.__name__),
                )
                delay = 5.0

            if delay and self._running:
                print(f"[tiktok] reintentando en {delay:.0f}s…")

        self.connected = False
        self._running = False
        self._task = None

    async def stop(self) -> None:
        """Disconnect gracefully and make sure the loop task is finished."""
        self._running = False
        client = self._client
        if client is not None:
            try:
                await asyncio.wait_for(client.disconnect(), timeout=10)
            except Exception:
                pass
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        self._client = None
        self._task = None
        self.connected = False
        if self.state not in ("error", "offline"):
            self.state = "stopped"

    # ------------------------------------------------------------------ helpers
    def _apply_sign_key(self) -> None:
        if not self.sign_api_key:
            print("[tiktok] no sign API key; using anonymous signer (rate-limited).")
            return
        try:
            WebDefaults.tiktok_sign_api_key = self.sign_api_key
            print("[tiktok] using provided sign API key.")
        except Exception as exc:
            print(f"[tiktok] could not set sign API key: {exc}")

    def _fail(self, state: str, message: str) -> None:
        self.state = state
        self.connected = False
        self.last_error = message
        print(f"[tiktok] {state}: {message}")

    async def _sleep(self, seconds: float) -> None:
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while self._running and loop.time() < end:
            await asyncio.sleep(0.2)

    async def _connect_once(self) -> None:
        client = TikTokLiveClient(unique_id=self.unique_id)
        self._client = client
        self.state = "connecting"
        self.connected = False
        self.last_error = None
        self.room_id = None

        @client.on(ConnectEvent)
        async def on_connect(event) -> None:
            self.connected = True
            self.state = "connected"
            self.room_id = getattr(event, "room_id", None) or self.room_id
            print(f"[tiktok] connected to @{self.unique_id} (room {self.room_id})")

        @client.on(DisconnectEvent)
        async def on_disconnect(_event) -> None:
            self.connected = False
            if self.state == "connected":
                self.state = "ended"

        @client.on(JoinEvent)
        async def on_join(event) -> None:
            user = _user(event.user)
            print(f"[tiktok] JOIN  · {user.nickname} (@{user.id})")
            await self.bus.publish(Event(kind="join", user=user))

        @client.on(LikeEvent)
        async def on_like(event) -> None:
            user = _user(event.user)
            count = getattr(event, "count", 1) or 1
            await self.bus.publish(Event(kind="like", user=user, data={"count": count}))

        @client.on(FollowEvent)
        async def on_follow(event) -> None:
            user = _user(event.user)
            print(f"[tiktok] FOLLOW · {user.nickname}")
            await self.bus.publish(Event(kind="follow", user=user))

        @client.on(CommentEvent)
        async def on_comment(event) -> None:
            user = _user(event.user)
            text = getattr(event, "comment", "") or ""
            await self.bus.publish(Event(kind="comment", user=user, data={"text": text}))

        @client.on(GiftEvent)
        async def on_gift(event) -> None:
            gift = getattr(event, "gift", None)
            streaking = getattr(event, "streaking", None)
            if streaking is not None:
                if streaking:
                    return
            elif not getattr(event, "repeat_end", 1):
                return
            name = getattr(gift, "name", None) or getattr(event, "gift_name", "Gift")
            count = int(getattr(event, "repeat_count", 1) or 1)
            user = _user(event.user)
            print(f"[tiktok] GIFT  · {user.nickname}: {name} x{count}")
            await self.bus.publish(
                Event(
                    kind="gift",
                    user=user,
                    data={"gift": str(name), "count": count},
                )
            )

        @client.on(LiveEndEvent)
        async def on_live_end(_event) -> None:
            print("[tiktok] live ended.")
            self.state = "ended"

        print(f"[tiktok] connecting to @{self.unique_id} …")
        task = await client.start()
        self._task = task
        self.room_id = client.room_id or self.room_id

        if self._running and self.state == "connecting":
            self.connected = True
            self.state = "connected"

        try:
            await task
        finally:
            self.connected = False
            if self.state == "connected":
                self.state = "ended"
