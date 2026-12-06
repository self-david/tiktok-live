# WebSocket protocol

Server → browser (JSON text frames):

- `{ "type": "hello", "gifts": { "<gift>": "<action>" } }`
- `{ "type": "event", "event": { "kind": "...", "user": {id,nickname,avatar}, "data": {...}, "ts": number } }`
- `{ "type": "action", "action": { "name": "...", "user": {...}, "data": {...}, "ts": number } }`

Event kinds: `join`, `gift`, `comment`, `like`, `follow`, `share`.

Browser → server: any text (ignored) or use HTTP API.

HTTP:
- `GET /` frontend
- `GET /api/config` → `{ gifts, clients }`
- `POST /api/config` body `{ gifts: {...} }` saves mapping
- `POST /api/emit` body `{ kind, user, data }` injects an event (emulator)
- `POST /api/demo/start` / `POST /api/demo/stop`
- `WS /ws`
