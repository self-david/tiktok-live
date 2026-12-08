import * as THREE from "./vendor/three.module.js";
import { GameBase } from "/games/GameBase.js";
import { RobotArena } from "/games/robotArena.js";
import { BlankGame } from "/games/blank.js";
import { CirclesGame } from "/games/circles.js";
import { BossBattle } from "/games/bossBattle.js";
import { RaceGame } from "/games/race.js";
import { CookingGame } from "/games/cooking.js";

const API = location.origin;
const GAMES = {
  robotArena: RobotArena,
  circles: CirclesGame,
  bossBattle: BossBattle,
  race: RaceGame,
  cooking: CookingGame,
  blank: BlankGame,
};
const params = new URLSearchParams(location.search);
let gameName = params.get("game") || "robotArena";

const canvas = document.getElementById("game");
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(60, 1, 0.1, 1000);
camera.position.set(0, 18, 22);
camera.lookAt(0, 0, 0);

let game = null;
let giftMap = {};
function buildGame(name) {
  if (game) game.dispose?.();
  gameName = name;
  const Ctor = GAMES[name] || RobotArena;
  game = new Ctor({ scene, camera, renderer, canvas });
  game.init();
  game.setGiftMap?.(giftMap);
  document.title = "TikTok LIVE Bot — " + name;
  window.__game = game;
  resize();
}
buildGame(gameName);

function resize() {
  const w = window.innerWidth, h = window.innerHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  game?.onResize?.(w, h);
}
window.addEventListener("resize", resize);
resize();

// AI voice: the engine serves a short WAV per reply.
let aiAudio = null;
let aiVoiceConf = { enabled: false, volume: 0.9 };

function playAiVoice(ai) {
  const url = ai?.audio?.url;
  if (!url || !aiVoiceConf.enabled) return;
  try {
    if (aiAudio) aiAudio.pause();
    aiAudio = new Audio(url.startsWith("http") ? url : API + url);
    aiAudio.volume = Math.max(0, Math.min(1, aiVoiceConf.volume ?? 0.9));
    aiAudio.play().catch(() => {});
  } catch {}
}

// WebSocket
const statusEl = document.getElementById("status");
const clientsEl = document.getElementById("clients");
let ws;
function connect() {
  ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
  ws.onopen = () => { statusEl.textContent = "conectado"; };
  ws.onclose = () => { statusEl.textContent = "desconectado"; setTimeout(connect, 1500); };
  ws.onmessage = (ev) => {
    let msg; try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.type === "hello") {
      giftMap = msg.gifts || {};
      game?.setGiftMap?.(giftMap);
      if (msg.settings?.tts) aiVoiceConf = msg.settings.tts;
    } else if (msg.type === "event") {
      game?.onEvent?.(msg.event);
    } else if (msg.type === "action") {
      game?.onAction?.(msg.action);
    } else if (msg.type === "ai") {
      game?.onAI?.(msg.ai?.text || "");
      playAiVoice(msg.ai);
    }
  };
}
connect();

function post(url, body) {
  const full = url.startsWith("http") ? url : (API + url);
  return fetch(full, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

document.getElementById("sendGift").onclick = () => {
  post("/api/emit", {
    kind: "gift",
    user: { id: "emulator", nickname: document.getElementById("nick").value || "Emulator" },
    data: { gift: document.getElementById("giftSel").value, count: 1 },
  });
};
document.getElementById("sendComment").onclick = () => {
  post("/api/emit", {
    kind: "comment",
    user: { id: "emulator", nickname: document.getElementById("nick").value || "Emulator" },
    data: { text: document.getElementById("comment").value },
  });
};
document.getElementById("sendJoin").onclick = () => {
  post("/api/emit", {
    kind: "join",
    user: { id: "emulator", nickname: document.getElementById("nick").value || "Emulator" },
    data: {},
  });
};

const winClose = document.getElementById("winClose");
if (winClose) winClose.onclick = () => {
  try {
    const w = window.__TAURI__?.window?.getCurrentWindow?.();
    if (w) { w.close(); return; }
  } catch (e) {}
  window.close();
};

document.getElementById("demoStart").onclick = () => post("/api/demo/start", {});
document.getElementById("demoStop").onclick = () => post("/api/demo/stop", {});
const ttStatus = document.getElementById("ttStatus");
document.getElementById("ttStart").onclick = async () => {
  const user = document.getElementById("ttUser").value.trim();
  if (!user) { ttStatus.textContent = "TikTok: falta usuario"; return; }
  ttStatus.textContent = "TikTok: conectando…";
  try {
    const r = await post("/api/tiktok/start", { user });
    const j = await r.json();
    ttStatus.textContent = j.ok ? "TikTok: conectado a " + (j.user || user) : "TikTok: error";
  } catch { ttStatus.textContent = "TikTok: error"; }
};
document.getElementById("ttStop").onclick = async () => {
  await post("/api/tiktok/stop", {});
  ttStatus.textContent = "TikTok: desconectado";
};

const zones = ["none", "top", "bottom", "green", "transparent"];
let zi = 0;
function applyZone(z) {
  document.body.className = "zone-" + z;
  resize();
}
window.addEventListener("keydown", (e) => {
  if (e.key === "c" || e.key === "C") {
    zi = (zi + 1) % zones.length;
    applyZone(zones[zi]);
  }
  if (e.key === "g" || e.key === "G") {
    const names = Object.keys(GAMES);
    const i = (names.indexOf(gameName) + 1) % names.length;
    buildGame(names[i]);
    resize();
  }
});

const clock = new THREE.Clock();
function loop() {
  requestAnimationFrame(loop);
  const dt = clock.getDelta();
  game?.update?.(dt);
  renderer.render(scene, camera);
}
loop();

setInterval(async () => {
  try {
    const r = await fetch(API + "/api/config");
    const j = await r.json();
    clientsEl.textContent = "clientes: " + j.clients;
  } catch {}
}, 3000);
