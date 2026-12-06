import * as THREE from "three";
import { RobotArena } from "../games/robotArena.js";
import { BlankGame } from "../games/blank.js";
import { CirclesGame } from "../games/circles.js";
import { BossBattle } from "../games/bossBattle.js";
import { RaceGame } from "../games/race.js";

const params = new URLSearchParams(location.search);

async function resolvePort() {
  const fromParam = Number(params.get("port"));
  if (fromParam > 0) return fromParam;
  if (window.__TAURI__?.core?.invoke) {
    try {
      const p = await window.__TAURI__.core.invoke("engine_port");
      if (typeof p === "number" && p > 0) return p;
    } catch {}
  }
  return 8799;
}
const GAMES = {
  robotArena: RobotArena,
  circles: CirclesGame,
  bossBattle: BossBattle,
  race: RaceGame,
  blank: BlankGame,
};
let gameName = params.get("game") || "robotArena";
if (!GAMES[gameName]) gameName = "robotArena";

// ---------------------------------------------------------------- renderer
const canvas = document.getElementById("game");
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(60, 1, 0.1, 1000);
camera.position.set(0, 18, 22);
camera.lookAt(0, 0, 0);

let game = null;
function buildGame(name) {
  if (game) game.dispose?.();
  gameName = GAMES[name] ? name : "robotArena";
  const Ctor = GAMES[gameName];
  game = new Ctor({ scene, camera, renderer, canvas });
  game.init();
  document.title = "Stream · " + gameName;
}
buildGame(gameName);

function resize() {
  const w = window.innerWidth;
  const h = window.innerHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  game?.onResize?.(w, h);
}
window.addEventListener("resize", resize);
resize();

// --------------------------------------------------------------- websocket
const dotEl = document.getElementById("status-dot");
const textEl = document.getElementById("status-text");

function setConnected(ok) {
  if (dotEl) dotEl.className = "dot " + (ok ? "dot--ok" : "dot--off");
  if (textEl) textEl.textContent = ok ? "conectado" : "reconectando…";
}

let ws = null;
let retryTimer = null;

function connect() {
  const port = window.__enginePort || 8799;
  try {
    ws = new WebSocket(`ws://127.0.0.1:${port}/ws`);
  } catch {
    retryTimer = setTimeout(connect, 2000);
    return;
  }
  ws.onopen = () => setConnected(true);
  ws.onerror = () => ws && ws.close();
  ws.onclose = () => {
    setConnected(false);
    retryTimer = setTimeout(connect, 2000);
  };
  ws.onmessage = (event) => {
    let message;
    try {
      message = JSON.parse(event.data);
    } catch {
      return;
    }
    if (message.type === "event") game?.onEvent?.(message.event);
    else if (message.type === "action") game?.onAction?.(message.action);
  };
}
resolvePort().then((port) => {
  window.__enginePort = port;
  connect();
});

window.addEventListener("beforeunload", () => {
  clearTimeout(retryTimer);
  if (ws) ws.close();
});

// ------------------------------------------------------------ window chrome
const closeBtn = document.getElementById("winClose");
if (closeBtn) {
  closeBtn.onclick = () => {
    const tauri = window.__TAURI__;
    if (tauri?.window?.getCurrentWindow) {
      tauri.window.getCurrentWindow().close();
      return;
    }
    window.close();
  };
}

// Camera-safe area + game switching, same keys as the web version.
const zones = ["none", "top", "bottom", "green", "transparent"];
let zi = 0;
function applyZone(zone) {
  document.body.className = "zone-" + zone;
  resize();
}

window.addEventListener("keydown", (event) => {
  if (event.key === "c" || event.key === "C") {
    zi = (zi + 1) % zones.length;
    applyZone(zones[zi]);
  }
  if (event.key === "g" || event.key === "G") {
    const names = Object.keys(GAMES);
    const index = (names.indexOf(gameName) + 1) % names.length;
    buildGame(names[index]);
    resize();
  }
});

// --------------------------------------------------------------- animation
const clock = new THREE.Clock();
function loop() {
  requestAnimationFrame(loop);
  game?.update?.(clock.getDelta());
  renderer.render(scene, camera);
}
loop();
