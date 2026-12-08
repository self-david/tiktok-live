import * as THREE from "./vendor/three.module.js";
import { RobotArena } from "../games/robotArena.js";
import { BlankGame } from "../games/blank.js";
import { CirclesGame } from "../games/circles.js";
import { BossBattle } from "../games/bossBattle.js";
import { RaceGame } from "../games/race.js";
import { CookingGame } from "../games/cooking.js";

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
  cooking: CookingGame,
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
let giftMap = {};
function buildGame(name) {
  if (game) game.dispose?.();
  gameName = GAMES[name] ? name : "robotArena";
  const Ctor = GAMES[gameName];
  game = new Ctor({ scene, camera, renderer, canvas });
  game.init();
  game.setGiftMap?.(giftMap);
  document.title = "Stream · " + gameName;
  window.__game = game;
  resize();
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

// ---------------------------------------------------------------- settings
const DEFAULT_SETTINGS = {
  audio: { master: 0.8, muted: false },
  sounds: {
    join: { sound: "pop", volume: 0.6 },
    comment: { sound: "none", volume: 0.6 },
    gift: { sound: "none", volume: 0.8 },
    like: { sound: "none", volume: 0.5 },
    follow: { sound: "chime", volume: 0.7 },
    action: { sound: "coin", volume: 0.9 },
  },
  animations: { enabled: true, style: "confetti", duration: 1.8, intensity: 0.8 },
};

let settings = DEFAULT_SETTINGS;

async function loadSettings(port) {
  try {
    const response = await fetch(`http://127.0.0.1:${port}/api/settings`, {
      cache: "no-store",
    });
    const data = await response.json();
    if (data.settings) settings = data.settings;
  } catch {
    // The websocket hello also carries the settings once the motor is ready.
  }
}

// ------------------------------------------------------------------- audio
let audioCtx = null;

function ensureAudio() {
  if (!audioCtx) {
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (Ctor) audioCtx = new Ctor();
  }
  if (audioCtx && audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
  return audioCtx;
}

function tone(context, out, freq, start, duration, type = "sine", gain = 0.2) {
  const osc = context.createOscillator();
  const env = context.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, start);
  env.gain.setValueAtTime(0.0001, start);
  env.gain.exponentialRampToValueAtTime(Math.max(0.0001, gain), start + 0.012);
  env.gain.exponentialRampToValueAtTime(0.0001, start + duration);
  osc.connect(env);
  env.connect(out);
  osc.start(start);
  osc.stop(start + duration + 0.03);
}

const PLAYERS = {
  chime(context, out) {
    const t = context.currentTime;
    tone(context, out, 880, t, 0.18, "sine", 0.25);
    tone(context, out, 1320, t + 0.08, 0.26, "sine", 0.18);
  },
  pop(context, out) {
    const t = context.currentTime;
    tone(context, out, 420, t, 0.1, "triangle", 0.3);
    tone(context, out, 180, t + 0.02, 0.09, "sine", 0.2);
  },
  coin(context, out) {
    const t = context.currentTime;
    tone(context, out, 988, t, 0.08, "square", 0.14);
    tone(context, out, 1319, t + 0.07, 0.2, "square", 0.11);
  },
  cheer(context, out) {
    const t = context.currentTime;
    [523, 659, 784, 1047].forEach((freq, index) => {
      tone(context, out, freq, t + index * 0.07, 0.3, "triangle", 0.16);
    });
  },
  whoosh(context, out) {
    const t = context.currentTime;
    const osc = context.createOscillator();
    const env = context.createGain();
    osc.type = "sawtooth";
    osc.frequency.setValueAtTime(180, t);
    osc.frequency.exponentialRampToValueAtTime(900, t + 0.28);
    env.gain.setValueAtTime(0.0001, t);
    env.gain.exponentialRampToValueAtTime(0.12, t + 0.05);
    env.gain.exponentialRampToValueAtTime(0.0001, t + 0.32);
    osc.connect(env);
    env.connect(out);
    osc.start(t);
    osc.stop(t + 0.35);
  },
  alert(context, out) {
    const t = context.currentTime;
    tone(context, out, 740, t, 0.12, "square", 0.14);
    tone(context, out, 740, t + 0.16, 0.12, "square", 0.14);
  },
};

function playSound(name, volume = 1) {
  if (!name || name === "none") return;
  const audio = settings?.audio || {};
  if (audio.muted) return;
  const player = PLAYERS[name];
  if (!player) return;
  const context = ensureAudio();
  if (!context) return;
  const out = context.createGain();
  out.gain.value = Math.max(0, Math.min(1, volume * (audio.master ?? 1)));
  out.connect(context.destination);
  player(context, out);
}

window.addEventListener("pointerdown", ensureAudio, { once: true });
window.addEventListener("keydown", ensureAudio, { once: true });

// ------------------------------------------------------------------ alerts
const alertLayer = document.getElementById("alert-layer");
const ALERT_COLORS = ["#fe2c55", "#25f4ee", "#ffd166", "#a78bfa", "#2ee6a8", "#ff8fab"];

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[char]);
}

function showAlert(user, label) {
  const anim = settings?.animations || {};
  if (!anim.enabled || anim.style === "none" || !alertLayer) return;

  const duration = Math.max(0.4, Number(anim.duration) || 1.8);
  const intensity = Math.max(0, Math.min(1, Number(anim.intensity) || 0));
  const nickname = user?.nickname || user?.id || "?";
  const initial = nickname.trim().charAt(0).toUpperCase() || "?";

  const alert = document.createElement("div");
  alert.className = `alert alert--${anim.style}`;

  const card = document.createElement("div");
  card.className = "alert__card";
  card.innerHTML = `<span class="alert__avatar">${escapeHtml(initial)}</span>
    <span class="alert__text"><strong>${escapeHtml(nickname)}</strong><span>${escapeHtml(label || "")}</span></span>`;
  alert.appendChild(card);

  const count = Math.round(6 + intensity * 24);
  for (let index = 0; index < count; index += 1) {
    const particle = document.createElement("span");
    particle.className = "alert__particle";
    const color = ALERT_COLORS[index % ALERT_COLORS.length];
    if (anim.style === "confetti") {
      particle.style.left = `${Math.random() * 100}%`;
      particle.style.background = color;
      particle.style.animationDelay = `${Math.random() * 0.25}s`;
      particle.style.animationDuration = `${duration * 0.8 + Math.random() * 0.6}s`;
    } else if (anim.style === "burst") {
      const angle = Math.random() * Math.PI * 2;
      const distance = 30 + Math.random() * (60 + intensity * 90);
      particle.style.setProperty("--dx", `${Math.cos(angle) * distance}px`);
      particle.style.setProperty("--dy", `${Math.sin(angle) * distance}px`);
      particle.style.background = color;
      particle.style.animationDuration = `${duration * 0.55 + Math.random() * 0.3}s`;
    } else {
      particle.textContent = "♥";
      particle.style.left = `${12 + Math.random() * 76}%`;
      particle.style.color = color;
      particle.style.animationDelay = `${Math.random() * 0.4}s`;
      particle.style.animationDuration = `${duration * 0.8 + Math.random() * 0.5}s`;
    }
    alert.appendChild(particle);
  }

  alertLayer.appendChild(alert);
  while (alertLayer.children.length > 3) alertLayer.removeChild(alertLayer.firstChild);
  setTimeout(() => {
    alert.classList.add("alert--out");
    setTimeout(() => alert.remove(), 350);
  }, duration * 1000);
}

// ----------------------------------------------------------------- AI voice
let aiAudio = null;
let aiAudioQueue = [];

function playAiVoice(ai) {
  const conf = settings?.tts || {};
  const url = ai?.audio?.url;
  if (!url || !conf.enabled) return;
  if (settings?.audio?.muted) return;
  const port = window.__enginePort || 8799;
  const full = url.startsWith("http") ? url : `http://127.0.0.1:${port}${url}`;
  const play = (src) => {
    try {
      if (aiAudio) aiAudio.pause();
      aiAudio = new Audio(src);
      aiAudio.volume = Math.max(
        0,
        Math.min(1, (conf.volume ?? 0.9) * (settings?.audio?.master ?? 1))
      );
      aiAudio.onended = () => {
        const next = aiAudioQueue.shift();
        if (next) play(next);
      };
      aiAudio.play().catch(() => {
        // Browsers block audio until the first user gesture: keep it for later.
        aiAudioQueue.push(src);
      });
    } catch {
      aiAudioQueue.push(src);
    }
  };
  play(full);
}

window.addEventListener("pointerdown", () => {
  ensureAudio();
  const next = aiAudioQueue.shift();
  if (next) playAiVoice({ audio: { url: next } });
}, { once: true });

// --------------------------------------------------------------- AI caption
const aiCaption = document.getElementById("ai-caption");
let aiCaptionTimer = null;

function showAiCaption(text, nickname) {
  if (!aiCaption || !text) return;
  aiCaption.textContent = "";
  const label = document.createElement("strong");
  label.textContent = nickname ? `IA · @${nickname}` : "IA · co-host";
  const body = document.createElement("span");
  body.textContent = text;
  aiCaption.append(label, body);
  aiCaption.classList.add("ai-caption--show");
  clearTimeout(aiCaptionTimer);
  aiCaptionTimer = setTimeout(() => {
    aiCaption.classList.remove("ai-caption--show");
  }, 9000);
}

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
    if (message.type === "hello") {
      if (message.settings) settings = message.settings;
      giftMap = message.gifts || {};
      game?.setGiftMap?.(giftMap);
      return;
    }
    if (message.type === "event") {
      const payload = message.event || {};
      game?.onEvent?.(payload);
      const conf = settings?.sounds?.[payload.kind];
      if (conf) playSound(conf.sound, conf.volume);
    } else if (message.type === "action") {
      const action = message.action || {};
      game?.onAction?.(action);
      const conf = settings?.sounds?.action || { sound: "coin", volume: 0.9 };
      playSound(conf.sound, conf.volume);
      const label = action.data?.gift
        ? `${action.data.gift} · ${action.name}`
        : action.name;
      showAlert(action.user, label);
    } else if (message.type === "ai") {
      const ai = message.ai || {};
      game?.onAI?.(ai.text || "");
      showAiCaption(ai.text || "", ai.user?.nickname);
      playAiVoice(ai);
    } else if (message.type === "settings") {
      settings = message.settings || settings;
    }
  };
}
resolvePort().then(async (port) => {
  window.__enginePort = port;
  await loadSettings(port);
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
