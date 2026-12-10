# WebSocket protocol

Server → browser (JSON text frames):

- `{ "type": "hello", "gifts": { "<gift>": "<action>" } }`
- `{ "type": "event", "event": { "kind": "...", "user": {id,nickname,avatar}, "data": {...}, "ts": number } }`
- `{ "type": "action", "action": { "name": "...", "user": {...}, "data": {...}, "ts": number } }`
- `{ "type": "ai", "ai": { "kind": "ai", "text": "...", "user": {...}, "event": "comment|join|gift", "model": "...", "audio": { "url": "/api/tts/audio/<archivo>.wav", "engine": "kokoro|supertonic", "voice": "...", "ms": number } | null, "ts": number } }`

Event kinds: `join`, `gift`, `comment`, `like`, `follow`, `share`.

Browser → server: any text (ignored) or use HTTP API.

El motor solo acepta conexiones locales: el `Host` tiene que ser `127.0.0.1`, `localhost`
o `tauri.localhost`, y cualquier `Origin` ajeno se rechaza con 403 (también en `/ws`).
La `sign_api_key` nunca se devuelve: `GET /api/settings` informa `tiktok.has_sign_api_key`
y el campo `sign_api_key` siempre llega vacío. Al guardar, un campo vacío conserva la key
guardada; `tiktok.clear_sign_api_key: true` la borra.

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
- `POST /api/ollama/test` body `{ ai, prompt }` → genera una respuesta de prueba (también acepta modelos `groq/...`)
- `GET /api/groq/status` → `{ configured, keys: [{name, masked}], models: ["groq/..."] }`
- `POST /api/groq/keys` body `{ name, key }` → guarda o reemplaza una key (la key nunca se devuelve)
- `DELETE /api/groq/keys/<name>` → borra una key por nombre
- `POST /api/groq/test` body `{ model? }` → prueba la rotación de keys con una respuesta corta
- `GET /api/tts/status` → motor, voces, modelo descargado, progreso y último error
- `POST /api/tts/download` body `{ engine }` → descarga el modelo de voz en segundo plano
- `POST /api/tts/test` body `{ tts, text? }` → genera un WAV de prueba y devuelve su URL
- `GET /api/tts/audio/<archivo>.wav` → audio sintetizado (se borra a los 10 minutos)
- `GET /api/stories/status` → estado del creador: categorías, progreso (`step`, `label`, `percent`, `retries`), audio (`audio`), log de agentes y carpeta
- `POST /api/stories/plan` body `{ idea, elements?, category, minutes, orchestrator? }` → devuelve el borrador completo (título, descripción, elementos, prompt, escenas y participantes) sin escribir la historia
- `GET /api/stories/tests` → catálogo de pruebas del creador, con el último resultado de cada una
- `POST /api/stories/tests/run` body `{ id }` → ejecuta una prueba y devuelve su resultado (tiempos, salida y errores)
- `POST /api/stories/create` body `{ title?, description, prompt, elements?, category, minutes, model?, participants: [{name, voice, role, description?, gender?}] }` → inicia la generación en segundo plano
- `POST /api/stories/categories` body `{ categories: [{id, label, brief, prompt}] }` → guarda las categorías (y su system prompt); devuelve la lista normalizada
- `POST /api/stories/<id>/audio` → sintetiza todas las líneas de la historia en un solo WAV (en segundo plano; el progreso sale en `audio` de `/api/stories/status`)
- `GET /api/stories/audio/<archivo>.wav` → audio de una historia; con `?download=1` se descarga como archivo (`Content-Disposition: attachment`)
- `GET /api/stories` → historias guardadas (`{ ok, items: [{id, title, category_label, created_at, scenes, lines, words, file, has_audio}] }`)
- `GET /api/stories/<id>` → historia completa (JSON del archivo) más `audio: { url, seconds, bytes, updated }`
- `DELETE /api/stories/<id>` → borra el archivo
- `GET /api/roblox/status` → estado del creador Roblox: progreso, modelos, plantillas, sets y cast
- `GET /api/roblox/templates` → plantillas incluidas y propias
- `POST /api/roblox/templates` body `{ label, brief }` → crea o reemplaza una plantilla propia
- `DELETE /api/roblox/templates/<id>` → borra una plantilla propia (las incluidas no se borran)
- `POST /api/roblox/plan` body `{ idea, template, seconds, elements?, protagonist?, model? }` → escribe el guion (gancho, desarrollo, cierre) sin guardarlo
- `POST /api/roblox/create` body `{ idea, template, seconds, hook?, development?, twist?, title?, town?, protagonist?, model? }` → guarda el guion editado y arranca el render del `out.mp4` (si el motor Town tiene Blender/ffmpeg); si faltan las tres partes, lo genera en segundo plano
- `GET /api/roblox` → videos guardados (`{ ok, items: [{id, title, template_label, seconds, words, beats, created_at, has_video}] }`)
- `GET /api/roblox/<id>` → guion completo con `hook`, `development`, `twist`, `script`, `beats`, `seconds`, `has_video`, `video_url` y `render`
- `GET /api/roblox/<id>/video` → archivo `out.mp4` renderizado (404 si todavía no existe)
- `POST /api/roblox/<id>/render` → genera (o regenera) el `out.mp4` en segundo plano
- `POST /api/roblox/<id>/export` body `{ engine_dir? }` → escribe `script.txt`, `plan.json` y `story.py`; con `engine_dir` también en `<engine>/bounce/clips/<id>` y devuelve el comando de voz
- `DELETE /api/roblox/<id>` → borra el guion y su carpeta exportada
- `GET /api/assets?kind=&q=` → catálogo de assets (`{ ok, items, kinds }`)
- `POST /api/assets` body `{ name, kind, tags?, notes?, data_url? }` → crea un asset; `data_url` es el archivo en base64 (máximo 8 MB)
- `PUT /api/assets/<id>` body `{ name?, kind?, tags?, notes?, data_url? }` → actualiza un asset (con `data_url` reemplaza el archivo)
- `DELETE /api/assets/<id>` → borra el asset y su archivo
- `GET /api/assets/file/<archivo>` → archivo del asset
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

## Story creator

The creator panel runs a small agent pipeline against the local Ollama model
(`backend/core/logic/stories.py`): an architect drafts premise, characters and
scenes, a writer expands each scene into lines cast to the participants, then a
narrative critic and a character validator review that scene and an editor
rewrites it once if either found problems.

Each story is written to `%APPDATA%/TikTokLiveDesktop/stories/<fecha>-<slug>.json`
(override with `TIKTOK_STORIES_DIR`). Shape:

```json
{
  "version": 1,
  "id": "20261208-092710-la-puerta-del-fondo",
  "title": "...",
  "category": "terror",
  "category_label": "Terror",
  "description": "...",
  "elements": "...",
  "prompt": "...",
  "premise": "...",
  "characters": [{ "nombre": "...", "genero": "femenino|masculino", "rol": "...", "descripcion": "..." }],
  "participants": [{ "name": "Narradora", "voice": "F1", "role": "narrador", "description": "...", "gender": "femenino" }],
  "scenes": [
    {
      "number": 1,
      "title": "...",
      "lines": [{ "participant": "Narradora", "voice": "ef_dora", "text": "..." }],
      "review": { "narrative": [], "characters": [], "edited": true }
    }
  ],
  "model": "nemotron-3.5-bolt:e4b",
  "created_at": "2026-12-08T09:27:10",
  "stats": { "scenes": 1, "lines": 10, "words": 109, "seconds": 299.8 }
}
```

Every line carries its `voice`, so a later player can synthesize audio per
participant without re-reading the story configuration.

Categories are editable from the panel and live in
`%APPDATA%/TikTokLiveDesktop/config/story-categories.json` as
`[{ "id", "label", "brief", "prompt" }]`; `brief` is the consigna shown in the
form and `prompt` is appended to the architect and writer system messages. When
the file is missing the built-in defaults are used.

The server sends permissive CORS headers because the desktop UI runs on
`http://tauri.localhost` (or the Vite dev server) while the engine listens on
`127.0.0.1:8799`.
