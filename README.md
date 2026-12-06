# TikTok LIVE Bot (3D)

Escucha tu LIVE de TikTok (regalos, comentarios, likes, entradas), decide qué hacer con cada regalo y lo dibuja en una página web 3D que transmitís como una ventana más.

El **juego** (render) está separado de la **lógica** (escucha + decisiones), así podés cambiar de temática o de plataforma sin tocar el otro lado.

## Requisitos

- Python 3.10+
- Google Chrome / Edge

## Instalación

```bash
pip install -r requirements.txt
```

## Uso

Modo demo (sin estar en vivo):

```bash
python backend/bot.py --demo
```

Abrí http://127.0.0.1:8787. Usá el panel "Emulador" o dejá que el demo genere eventos solo.

Modo LIVE real:

```bash
python backend/bot.py --user @tu_usuario
```

## Configurar regalos

Editá `config/gifts.json` (o el panel web) para mapear regalo → acción. Acciones disponibles en el juego de ejemplo: `burst`, `shockwave`, `heal`, `spin`, `cheer`.

## Cámara

Tecla `C` cambia la zona libre para tu cámara (arriba/abajo/verde/transparente/ninguna). Tecla `G` cambia de juego.

## App de escritorio (Windows)

La app Tauri tiene dos ventanas:

1. **Panel** (`desktop/ui/`): configura el usuario de TikTok, conecta/desconecta el LIVE,
   mapea regalos → acciones, ve la actividad en vivo y abre la ventana de stream.
2. **Stream** (`desktop/ui/public/game/`): overlay 3D sin bordes, se abre con
   `?game=<nombre>` y es la ventana que capturás en OBS.

Compilar el motor Python como sidecar y luego la app:

```bash
powershell -ExecutionPolicy Bypass -File desktop/build-sidecar.ps1
cd desktop/src-tauri && npx @tauri-apps/cli build
```

Para desarrollo:

```bash
cd desktop/ui && npm install && npm run dev   # panel en http://localhost:5173
cd desktop/src-tauri && npx @tauri-apps/cli dev
```

El motor se instala en la carpeta `tiktok-sidecar/` junto a la app (sin
temporales `_MEI`) y escucha en `127.0.0.1:8799`; si el sidecar no está compilado
el panel muestra "Motor sin conexión" en lugar de cerrarse.

## Crear tu propio juego

Ver `AGENTS.md`.
