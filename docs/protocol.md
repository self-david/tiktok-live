# WebSocket protocol

Server → browser (JSON text frames):

- `{ "type": "hello", "gifts": { "<gift>": "<action>" } }`
- `{ "type": "event", "event": { "kind": "...", "user": {id,nickname,avatar}, "data": {...}, "ts": number } }`
- `{ "type": "action", "action": { "name": "...", "user": {...}, "data": {...}, "ts": number } }`
- `{ "type": "ai", "ai": { "kind": "ai", "text": "...", "user": {...}, "event": "comment|join|gift", "model": "...", "audio": { "url": "/api/tts/audio/<archivo>.wav", "engine": "kokoro|supertonic", "voice": "...", "ms": number } | null, "ts": number } }`

Event kinds: `join`, `gift`, `comment`, `like`, `follow`, `share`.

Browser → server: any text (ignored) or use HTTP API.

HTTP:

- `GET /` frontend (browser mode)
- `GET /api/config` → `{ gifts, clients }`
- `POST /api/config` body `{ gifts: {...} }` saves mapping
- `POST /api/emit` body `{ kind, user, data }` injects an event (emulator)
- `POST /api/demo/start` / `POST /api/demo/stop`
- `POST /api/tiktok/start` body `{ user, sign_api_key? }` → `{ ok, state, ... }`
- `POST /api/tiktok/stop` → disconnects and returns the new status
- `GET /api/tiktok/status` → `{ running, connected, connecting, state, error, user, room_id, demo, clients }`
- `GET /api/ai/status` → `{ enabled, model, respond_to, last_text, last_error, queue, pull }`
- `GET /api/ollama/status?base_url=...` → instalación, servicio, versión, modelos y estado del pull
- `POST /api/ollama/install` → abre la página oficial de descarga de Ollama
- `POST /api/ollama/pull` body `{ model }` → inicia la descarga en segundo plano
- `GET /api/ollama/pull/status` → progreso de la descarga
- `POST /api/ollama/test` body `{ ai, prompt }` → genera una respuesta de prueba
- `GET /api/tts/status` → motor, voces, modelo descargado, progreso y último error
- `POST /api/tts/download` body `{ engine }` → descarga el modelo de voz en segundo plano
- `POST /api/tts/test` body `{ tts, text? }` → genera un WAV de prueba y devuelve su URL
- `GET /api/tts/audio/<archivo>.wav` → audio sintetizado (se borra a los 10 minutos)
- `WS /ws`

`state` is one of `idle`, `connecting`, `connected`, `ended`, `offline`, `error`, `stopped`.
The desktop panel polls `/api/tiktok/status` every 1.5s and also receives every event on `/ws`.

The AI service reads the configured events (comments, joins, gifts), asks the local
Ollama model for a short reply, and broadcasts it as `type: "ai"`. It never publishes
to TikTok; the overlay and the panel only display the generated text.

The voice service (`backend/core/logic/tts.py`) turns each AI reply into a short WAV with
Kokoro-82M (Apache 2.0) or Supertonic 3 (weights: OpenRAIL-M, runtime: MIT), both through
sherpa-onnx on CPU. Models are downloaded on demand to
`%APPDATA%/TikTokLiveDesktop/models/tts` and cached audio goes to
`%APPDATA%/TikTokLiveDesktop/models/audio`. If the voice is off, disabled, or the model is
missing, the `ai` message carries `audio: null` and only the text is shown.

The server sends permissive CORS headers because the desktop UI runs on
`http://tauri.localhost` (or the Vite dev server) while the engine listens on
`127.0.0.1:8799`.
