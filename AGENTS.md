# AGENTS.md — TikTok LIVE Bot

This project separates **listening/logic** (Python, `backend/`) from **rendering** (browser, `frontend/games/`).
The two sides talk through the WebSocket protocol in `docs/protocol.md`.

## To build a new game

1. Copy `frontend/games/blank.js` to `frontend/games/<name>.js`.
2. Implement `GameBase` methods: `init`, `onEvent`, `onAction`, `update`.
   - `onEvent(event)` receives raw LIVE events (join/gift/comment/like/...).
   - `onAction(action)` receives queued, deduped gift actions (name from `config/gifts.json`).
3. Register it in `frontend/static/main.js` (`GAMES` map) and add an `<option>` if needed.
4. Open with `?game=<name>`.

Rules:
- Games must NOT decide logic. They only render.
- Gift → action mapping lives in `config/gifts.json` (editable, hot-reloaded on save).
- Streak dedup and queueing are handled by the backend; games receive one action per streak.

## Backend

- `backend/bot.py` entry point. `--user @handle` for real TikTok, `--demo` for emulator.
- Adapters live in `backend/core/adapters/`. Add a new platform by subclassing the adapter pattern and publishing normalized `Event`s to the bus.
- Logic (gift map, queue, streak) lives in `backend/core/logic/`.
