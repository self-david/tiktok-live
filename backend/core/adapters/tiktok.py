"""TikTok LIVE adapter using TikTokLive (optional dependency)."""
from __future__ import annotations

import asyncio
import os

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
    )
    from TikTokLive.client.errors import (
        UserOfflineError,
        UserNotFoundError,
        SignatureRateLimitError,
        SignAPIError,
    )

    TIKTOK_AVAILABLE = True
except Exception:  # pragma: no cover - optional
    TIKTOK_AVAILABLE = False


def _avatar(user) -> str | None:
    try:
        urls = getattr(user, "profile_picture_urls", None) or getattr(user, "avatar_thumb", None)
        if isinstance(urls, (list, tuple)) and urls:
            return urls[0]
        if isinstance(urls, str):
            return urls
    except Exception:
        pass
    return None


def _user(event_user) -> User:
    uid = str(getattr(event_user, "unique_id", None) or getattr(event_user, "id", None) or "unknown")
    nick = getattr(event_user, "nickname", None) or uid
    return User(id=uid, nickname=nick, avatar=_avatar(event_user))


class TikTokAdapter:
    def __init__(self, bus, unique_id: str, sign_api_key: str | None = None) -> None:
        self.bus = bus
        self.unique_id = unique_id.lstrip("@")
        self.sign_api_key = sign_api_key or os.getenv("SIGN_API_KEY") or os.getenv("TIKTOK_SIGN_API_KEY")
        self.running = True
        self.connected = False
        self.last_error: str | None = None

    async def run(self) -> None:
        if not TIKTOK_AVAILABLE:
            print("[tiktok] TikTokLive not installed; adapter disabled.")
            self.last_error = "TikTokLive not installed"
            return
        if self.sign_api_key:
            try:
                WebDefaults.tiktok_sign_api_key = self.sign_api_key
                print("[tiktok] using provided sign API key.")
            except Exception as exc:
                print(f"[tiktok] could not set sign API key: {exc}")
        else:
            print("[tiktok] no sign API key provided; using anonymous signer (rate-limited).")
        while self.running:
            try:
                await self._connect_once()
            except UserOfflineError:
                print(f"[tiktok] @{self.unique_id} is offline.")
                self.last_error = "user offline"
                self.connected = False
                self.running = False
                break
            except UserNotFoundError:
                print(f"[tiktok] user @{self.unique_id} not found.")
                self.last_error = "user not found"
                self.connected = False
                self.running = False
                break
            except SignatureRateLimitError as exc:
                print(f"[tiktok] SIGN RATE LIMIT: {exc}")
                print("[tiktok] Get a free API key at https://www.eulerstream.com/pricing and set SIGN_API_KEY.")
                self.last_error = "sign rate limit"
                self.connected = False
                await asyncio.sleep(30)
            except SignAPIError as exc:
                print(f"[tiktok] sign error: {exc}")
                self.last_error = str(exc)
                self.connected = False
                await asyncio.sleep(10)
            except Exception as exc:
                print(f"[tiktok] connection error: {exc}")
                self.last_error = str(exc)
                self.connected = False
            if not self.running:
                break
            print("[tiktok] reconnecting in 5s...")
            await asyncio.sleep(5)

    async def _connect_once(self) -> None:
        client = TikTokLiveClient(unique_id=self.unique_id)

        @client.on(JoinEvent)
        async def on_join(event):
            u = _user(event.user)
            print(f"[tiktok] JOIN  · {u.nickname} (@{u.id})")
            await self.bus.publish(Event(kind="join", user=u))

        @client.on(LikeEvent)
        async def on_like(event):
            u = _user(event.user)
            cnt = getattr(event, "count", 1)
            print(f"[tiktok] LIKE  · {u.nickname} x{cnt}")
            await self.bus.publish(Event(kind="like", user=u, data={"count": cnt}))

        @client.on(FollowEvent)
        async def on_follow(event):
            u = _user(event.user)
            print(f"[tiktok] FOLLOW · {u.nickname}")
            await self.bus.publish(Event(kind="follow", user=u))

        @client.on(CommentEvent)
        async def on_comment(event):
            u = _user(event.user)
            text = getattr(event, "comment", "")
            print(f"[tiktok] COMMENT · {u.nickname}: {text}")
            await self.bus.publish(Event(kind="comment", user=u, data={"text": text}))

        @client.on(GiftEvent)
        async def on_gift(event):
            repeat_end = getattr(event, "repeat_end", True)
            if not repeat_end:
                return
            repeat_count = getattr(event, "repeat_count", 1) or 1
            gift = getattr(event, "gift", None)
            gift_name = getattr(gift, "name", None) or getattr(event, "gift_name", "Gift")
            u = _user(event.user)
            print(f"[tiktok] GIFT  · {u.nickname}: {gift_name} x{repeat_count}")
            await self.bus.publish(
                Event(
                    kind="gift",
                    user=u,
                    data={"gift": gift_name, "count": int(repeat_count)},
                )
            )

        @client.on(LiveEndEvent)
        async def on_end(event):
            print("[tiktok] live ended.")
            try:
                client.disconnect(close_client=True)
            except Exception:
                pass
            self.running = False
            self.connected = False

        print(f"[tiktok] connecting to @{self.unique_id} ...")
        self.connected = True
        self.last_error = None
        await client.start()
        self.connected = False

    async def stop(self) -> None:
        self.running = False
