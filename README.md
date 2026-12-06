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

## Crear tu propio juego

Ver `AGENTS.md`.
