import { GameBase } from "./GameBase.js";
import { Hud } from "./hud.js";

// Cocina LIVE
// Los JOIN se convierten en clientes con un pedido. Las cuatro estaciones
// cocinan solas, el chef se mueve y sirve, y cada regalo acelera, llena,
// congela o da propina. Los sprites iniciales son emoji del sistema: no hay
// assets externos, licencias ni descargas; se pueden cambiar por SVGs después.
//
// Reglas del proyecto: el juego solo renderiza. El mapeo regalo -> acción y la
// cola/dedupe viven en el backend. Acá solo se muestran los efectos.

const VW = 405;
const VH = 720;
const SHIFT_SECONDS = 120;
const CLOSING_SECONDS = 6;
const MAX_CUSTOMERS = 4;
const CARD_W = 86;
const CARD_H = 94;
const CARD_GAP = 6;
const CARD_X0 = (VW - (MAX_CUSTOMERS * CARD_W + (MAX_CUSTOMERS - 1) * CARD_GAP)) / 2;
const CARD_Y = 82;
const STATION_Y = 212;
const STATION_W = 86;
const STATION_H = 94;
const STATION_X0 = (VW - (4 * STATION_W + 3 * 6)) / 2;
const STATION_STEP = STATION_W + 6;
const LEGEND_Y = 548;
const LEGEND_H = 162;

const FONT =
  'system-ui, -apple-system, "Segoe UI", "Segoe UI Emoji", "Apple Color Emoji", "Noto Color Emoji", sans-serif';
const EMOJI_FONT =
  '"Segoe UI Emoji", "Apple Color Emoji", "Noto Color Emoji", "Twemoji Mozilla", sans-serif';

const STATIONS = [
  { id: "grill", name: "Parrilla", icon: "🔥", color: "#ff8a3d" },
  { id: "fryer", name: "Freidora", icon: "🍳", color: "#ffd166" },
  { id: "prep", name: "Prep", icon: "🔪", color: "#9ad7ff" },
  { id: "stove", name: "Olla", icon: "🍲", color: "#ff6b9a" },
];

const DISHES = [
  {
    id: "burger",
    name: "Hamburguesa",
    icon: "🍔",
    station: "grill",
    time: 6.2,
    price: 12,
    keywords: ["burger", "hamburguesa", "burguer"],
  },
  {
    id: "pizza",
    name: "Pizza",
    icon: "🍕",
    station: "grill",
    time: 7.4,
    price: 14,
    keywords: ["pizza", "pizzas"],
  },
  {
    id: "donut",
    name: "Donut",
    icon: "🍩",
    station: "fryer",
    time: 4.2,
    price: 8,
    keywords: ["donut", "dona", "rosquilla"],
  },
  {
    id: "ramen",
    name: "Ramen",
    icon: "🍜",
    station: "stove",
    time: 5.5,
    price: 13,
    keywords: ["ramen", "fideo", "sopa"],
  },
  {
    id: "sushi",
    name: "Sushi",
    icon: "🍣",
    station: "prep",
    time: 4.0,
    price: 11,
    keywords: ["sushi", "nigiri"],
  },
  {
    id: "taco",
    name: "Taco",
    icon: "🌮",
    station: "prep",
    time: 4.6,
    price: 9,
    keywords: ["taco", "tacos"],
  },
];

const ACTION_INFO = {
  burst: { icon: "🔥", label: "Ráfaga", desc: "cocina x1.8 por 6 s", color: "#ff8a3d" },
  shockwave: { icon: "🌊", label: "Ola", desc: "llegan 2 clientes", color: "#25f4ee" },
  heal: { icon: "💗", label: "Paciencia", desc: "clientes al máximo", color: "#ff6b9a" },
  spin: { icon: "🍽️", label: "Plato listo", desc: "completa una cocción", color: "#ffd166" },
  cheer: { icon: "🪙", label: "Propina", desc: "+monedas y combo", color: "#2ee6a8" },
  rain: { icon: "🌧️", label: "Ingredientes", desc: "+8 monedas", color: "#a78bfa" },
  rainbow: { icon: "🌈", label: "Arcoíris", desc: "paciencia + combo", color: "#ff8fab" },
  boss: { icon: "⭐", label: "Crítico", desc: "cliente especial", color: "#ffd166" },
  minion: { icon: "🧑‍🍳", label: "Ayudante", desc: "cocina x1.5 por 10 s", color: "#9ad7ff" },
  freeze: { icon: "❄️", label: "Congelar", desc: "paciencia quieta 5 s", color: "#9ad7ff" },
  default: { icon: "🎁", label: "Sorpresa", desc: "+5 monedas", color: "#cfd6ea" },
};

const DEFAULT_GIFTS = {
  Rose: "burst",
  TikTok: "shockwave",
  Galaxy: "shockwave",
  Heart: "heal",
  Donut: "spin",
  GG: "cheer",
};

const GIFT_ICONS = {
  rose: "🌹",
  tiktok: "🎵",
  galaxy: "🌌",
  heart: "❤️",
  donut: "🍩",
  gg: "🎮",
  "finger heart": "🫰",
  "hand hearts": "🫶",
  "money gun": "🔫",
  corgi: "🐶",
  confetti: "🎉",
};

const WAVE_NAMES = ["Sofi", "Lucas", "Vale", "Nico", "Mica", "Juli", "Tomi", "Caro"];

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function hash(text) {
  let value = 0;
  for (let i = 0; i < text.length; i += 1) value = (value * 31 + text.charCodeAt(i)) >>> 0;
  return value;
}

function roundRect(ctx, x, y, w, h, r, fill, stroke, lineWidth = 1) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
  if (fill) {
    ctx.fillStyle = fill;
    ctx.fill();
  }
  if (stroke) {
    ctx.lineWidth = lineWidth;
    ctx.strokeStyle = stroke;
    ctx.stroke();
  }
}

function truncate(text, limit) {
  const value = String(text || "");
  if (value.length <= limit) return value;
  return `${value.slice(0, Math.max(1, limit - 1))}…`;
}

export class CookingGame extends GameBase {
  constructor(ctx) {
    super(ctx);
    this.hud = null;
    this.stage = { x: 0, y: 0, w: VW, h: VH, s: 1 };
    this.time = 0;
    this.shiftLeft = SHIFT_SECONDS;
    this.shiftNumber = 1;
    this.closing = false;
    this.closingAt = 0;
    this.lastShift = { coins: 0, served: 0, bestCombo: 0 };
    this.coins = 0;
    this.served = 0;
    this.combo = 0;
    this.bestCombo = 0;
    this.bestCoins = 0;
    this.bestServed = 0;
    this.likes = 0;
    this.boostUntil = 0;
    this.helperUntil = 0;
    this.freezeUntil = 0;
    this.customers = [];
    this.pending = [];
    this.known = new Set();
    this.chef = { x: VW / 2, y: 398, walk: 0, moving: false };
    this.chefBubble = null;
    this.banner = null;
    this.particles = [];
    this.floaters = [];
    this.rings = [];
    this.flyers = [];
    this.flash = null;
    this.giftMap = {};
    this.guestSeq = 0;
    this.waveSeq = 0;
    this.showHelp = false;
    this.stations = STATIONS.map((station, index) => ({
      ...station,
      x: STATION_X0 + index * STATION_STEP,
      y: STATION_Y,
      w: STATION_W,
      h: STATION_H,
      cooking: false,
      ready: false,
      progress: 0,
      dish: null,
      customerId: null,
      readyAt: 0,
      discardAt: 0,
    }));
    this._keyHandler = null;
  }

  init() {
    this.hud = new Hud();
    this.hud.resize(window.innerWidth, window.innerHeight);
    this._layout(window.innerWidth, window.innerHeight);
    this._keyHandler = (event) => {
      if (event.target && /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName)) return;
      if (event.key === "h" || event.key === "H") this.showHelp = !this.showHelp;
    };
    window.addEventListener("keydown", this._keyHandler);
    this._float(VW / 2, 196, "¡Cocina abierta! Esperando JOIN…", "#ffd166", 10);
  }

  dispose() {
    if (this._keyHandler) window.removeEventListener("keydown", this._keyHandler);
    this._keyHandler = null;
    this.hud?.dispose();
    this.hud = null;
    this.customers = [];
    this.pending = [];
    this.particles = [];
    this.floaters = [];
    this.rings = [];
    this.flyers = [];
    if (window.__game === this) delete window.__game;
  }

  onResize(w, h) {
    if (!this.hud) return;
    this.hud.resize(w, h);
    this._layout(w, h);
  }

  setGiftMap(map) {
    this.giftMap = map && typeof map === "object" ? map : {};
  }

  _layout(w, h) {
    const scale = Math.max(0.1, Math.min(w / VW, h / VH));
    const width = VW * scale;
    const height = VH * scale;
    this.stage = { x: (w - width) / 2, y: (h - height) / 2, w: width, h: height, s: scale };
  }

  _randomDish() {
    return DISHES[Math.floor(Math.random() * DISHES.length)];
  }

  _dishFromText(text) {
    const value = String(text || "").toLowerCase();
    for (const dish of DISHES) {
      if (dish.keywords.some((keyword) => value.includes(keyword))) return dish;
    }
    return null;
  }

  _customerId(user) {
    return String(user?.id || user?.nickname || `guest-${++this.guestSeq}`);
  }

  _newCustomer(user, dish, options = {}) {
    if (this.closing) return null;
    const id = this._customerId(user || {});
    if (this.known.has(id)) return null;
    this.known.add(id);
    const maxPatience = options.maxPatience || 20 + Math.random() * 8;
    const customer = {
      id,
      nickname: truncate((user?.nickname || user?.id || "invitado").trim() || "invitado", 14),
      dish,
      patience: maxPatience,
      maxPatience,
      enter: 1,
      glow: 1,
      state: "waiting",
      stateAt: 0,
      station: null,
      gold: Boolean(options.gold),
    };
    if (this.customers.length >= MAX_CUSTOMERS || this.pending.length) {
      this.pending.push(customer);
    } else {
      this.customers.push(customer);
    }
    this._float(VW / 2, 188, `¡${customer.nickname} pide ${dish.icon} ${dish.name}!`, "#ffd166", 10);
    return customer;
  }

  _promotePending() {
    if (this.closing) return;
    while (this.customers.length < MAX_CUSTOMERS && this.pending.length) {
      const customer = this.pending.shift();
      customer.enter = 1;
      customer.glow = 1;
      customer.patience = customer.maxPatience;
      customer.state = "waiting";
      customer.stateAt = 0;
      this.customers.push(customer);
      this._float(VW / 2, 188, `Mesa para ${customer.nickname}`, "#2ee6a8", 9);
    }
  }

  _highlight(userId) {
    if (!userId) return;
    const id = String(userId);
    const customer =
      this.customers.find((item) => item.id === id) || this.pending.find((item) => item.id === id);
    if (customer) customer.glow = 1.4;
  }

  _banner(text, color, sub = "") {
    this.banner = { text, color, sub, at: this.time, until: this.time + 2.1 };
  }

  _float(x, y, text, color = "#ffd166", size = 11) {
    this.floaters.push({
      x,
      y,
      text: String(text),
      color,
      size,
      life: 1.5,
      maxLife: 1.5,
      vy: -22,
    });
  }

  _ring(x, y, color, maxR = 160) {
    this.rings.push({ x, y, r: 8, maxR, color, life: 0.7, maxLife: 0.7 });
  }

  _fly(from, to, char, color = "#ffd166", size = 20, duration = 0.45) {
    this.flyers.push({ from, to, char, color, size, t: 0, duration });
  }

  _particle(x, y, options = {}) {
    const {
      vx = (Math.random() - 0.5) * 90,
      vy = -40 - Math.random() * 90,
      life = 0.9,
      size = 12,
      char = "",
      color = "#ffd166",
      gravity = 120,
    } = options;
    this.particles.push({
      x,
      y,
      vx,
      vy,
      life,
      maxLife: life,
      size,
      char,
      color,
      gravity,
    });
  }

  _burst(x, y, chars, count = 10, color = "#ffd166") {
    for (let i = 0; i < count; i += 1) {
      this._particle(x, y, {
        char: chars[i % chars.length],
        size: 9 + Math.random() * 9,
        color,
        life: 0.7 + Math.random() * 0.6,
        vy: -40 - Math.random() * 120,
      });
    }
  }

  _coins(x, y, count = 6) {
    this._burst(x, y, ["🪙"], count, "#ffd166");
  }

  _hearts(x, y, count = 6) {
    this._burst(x, y, ["💖", "💗", "❤️"], count, "#ff6b9a");
  }

  onEvent(event) {
    if (!event) return;
    if (this.closing) return;
    const user = event.user || {};
    if (event.kind === "join") {
      this._newCustomer(user, this._randomDish());
      return;
    }
    if (event.kind === "comment") {
      const text = String(event.data?.text || "").trim();
      if (!text) return;
      const dish = this._dishFromText(text);
      if (dish && !this.known.has(this._customerId(user))) {
        this._newCustomer(user, dish);
        this._float(VW / 2, 206, "Pedido por comentario 📝", "#9ad7ff", 9);
      } else {
        this.chefBubble = { text, until: this.time + 4.2 };
      }
      return;
    }
    if (event.kind === "like") {
      const count = Math.max(1, Math.min(30, Number(event.data?.count) || 1));
      const before = Math.floor(this.likes / 10);
      this.likes += count;
      const after = Math.floor(this.likes / 10);
      if (after > before) {
        const gain = (after - before) * 2;
        this.coins += gain;
        this._float(VW / 2, 214, `❤️ x10 · +${gain} 🪙`, "#ff6b9a", 10);
      }
      for (let i = 0; i < Math.min(5, count); i += 1) {
        this._hearts(30 + Math.random() * (VW - 60), 230 + Math.random() * 160, 1);
      }
      return;
    }
    if (event.kind === "follow") {
      this.coins += 5;
      this._banner("⭐ FOLLOW", "#2ee6a8", "+5 🪙");
      this._hearts(VW / 2, 300, 8);
      return;
    }
    if (event.kind === "share") {
      this.coins += 3;
      this._banner("📣 COMPARTIDO", "#9ad7ff", "+3 🪙");
    }
  }

  onAI(text) {
    const clean = String(text || "").trim();
    if (!clean) return;
    this.chefBubble = { text: clean.slice(0, 180), until: this.time + 7 };
  }

  onAction(action) {
    if (!action || this.closing) return;
    const info = ACTION_INFO[action.name] || ACTION_INFO.default;
    this._highlight(action.user?.id);
    this._banner(`${info.icon} ${info.label.toUpperCase()}`, info.color);
    this.flash = { color: info.color, at: this.time, until: this.time + 0.3 };

    switch (action.name) {
      case "burst": {
        this.boostUntil = Math.max(this.boostUntil, this.time + 6);
        for (const station of this.stations) {
          this._burst(station.x + station.w / 2, station.y + 50, ["🔥", "✨"], 5, "#ff8a3d");
        }
        break;
      }
      case "shockwave": {
        this._ring(VW / 2, 240, info.color, 300);
        for (let i = 0; i < 2; i += 1) {
          const name = WAVE_NAMES[Math.floor(Math.random() * WAVE_NAMES.length)];
          this._newCustomer({ id: `wave-${++this.waveSeq}`, nickname: name }, this._randomDish());
        }
        break;
      }
      case "heal": {
        for (const customer of this.customers) {
          customer.patience = customer.maxPatience;
          this._hearts(this._cardCenter(customer).x, this._cardCenter(customer).y - 10, 4);
        }
        for (const customer of this.pending) customer.patience = customer.maxPatience;
        this._hearts(VW / 2, 300, 10);
        break;
      }
      case "spin": {
        const cooking = this.stations.find((station) => station.cooking && !station.ready);
        if (cooking) {
          cooking.progress = 1;
          this._ring(cooking.x + cooking.w / 2, cooking.y + 50, info.color, 90);
        } else {
          const ready = this.stations.find((station) => station.ready);
          if (ready) {
            ready.readyAt = this.time - 1;
          } else {
            this._newCustomer(
              { id: `spin-${++this.waveSeq}`, nickname: "Plato sorpresa" },
              this._randomDish()
            );
          }
        }
        break;
      }
      case "cheer": {
        const gain = 10 + Math.min(20, this.combo * 2);
        this.coins += gain;
        this.combo += 1;
        this.bestCombo = Math.max(this.bestCombo, this.combo);
        this._coins(VW / 2, 300, 10);
        this.banner.sub = `+${gain} 🪙`;
        break;
      }
      case "rain": {
        this.coins += 8;
        this._burst(VW / 2, 210, ["🍅", "🧀", "🥬", "🍄", "🌶️"], 16, "#a78bfa");
        this.banner.sub = "+8 🪙";
        break;
      }
      case "rainbow": {
        for (const customer of [...this.customers, ...this.pending]) {
          customer.patience = customer.maxPatience;
        }
        this.combo += 1;
        this.bestCombo = Math.max(this.bestCombo, this.combo);
        ["#ff5c7a", "#ffa14a", "#ffe066", "#4ade80", "#60a5fa", "#c084fc"].forEach((color, index) => {
          window.setTimeout(() => {
            if (this.hud) this._ring(VW / 2, 300, color, 120 + index * 20);
          }, index * 55);
        });
        this._burst(VW / 2, 260, ["🌈", "✨"], 12, "#ff8fab");
        break;
      }
      case "boss": {
        this._newCustomer(
          { id: `boss-${++this.waveSeq}`, nickname: "El Crítico" },
          this._randomDish(),
          { gold: true, maxPatience: 30 }
        );
        this._ring(VW / 2, 240, "#ffd166", 220);
        break;
      }
      case "minion": {
        this.helperUntil = Math.max(this.helperUntil, this.time + 10);
        this._burst(this.chef.x, this.chef.y - 20, ["🧑‍🍳", "✨"], 8, "#9ad7ff");
        break;
      }
      case "freeze": {
        this.freezeUntil = Math.max(this.freezeUntil, this.time + 5);
        this._burst(VW / 2, 250, ["❄️", "✨"], 12, "#9ad7ff");
        break;
      }
      default: {
        this.coins += 5;
        this._coins(VW / 2, 300, 5);
        this.banner.sub = "+5 🪙";
      }
    }
  }

  update(dt) {
    const step = Math.min(0.05, Math.max(0, dt || 0));
    this.time += step;
    this._updateShift(step);
    if (!this.closing) {
      this._updateCustomers(step);
      this._updateStations(step);
      this._updateChef(step);
      this._promotePending();
    }
    this._updateEffects(step);
    this._draw();
  }

  _updateShift(step) {
    if (this.closing) {
      if (this.time >= this.closingAt + CLOSING_SECONDS) this._resetShift();
      return;
    }
    this.shiftLeft -= step;
    if (this.shiftLeft <= 0) {
      this.shiftLeft = 0;
      this.closing = true;
      this.closingAt = this.time;
      this.lastShift = { coins: this.coins, served: this.served, bestCombo: this.bestCombo };
      this.banner = null;
      this.chefBubble = null;
    }
  }

  _resetShift() {
    this.shiftNumber += 1;
    this.closing = false;
    this.shiftLeft = SHIFT_SECONDS;
    this.bestCoins = Math.max(this.bestCoins, this.coins);
    this.bestServed = Math.max(this.bestServed, this.served);
    this.coins = 0;
    this.served = 0;
    this.combo = 0;
    this.bestCombo = 0;
    this.customers = [];
    this.pending = [];
    this.known.clear();
    this.boostUntil = 0;
    this.helperUntil = 0;
    this.freezeUntil = 0;
    this.chef = { x: VW / 2, y: 398, walk: 0, moving: false };
    for (const station of this.stations) this._resetStation(station);
    this._banner(`TURNO ${this.shiftNumber}`, "#2ee6a8", "¡a cocinar!");
  }

  _updateCustomers(step) {
    const frozen = this.freezeUntil > this.time;
    for (const customer of this.customers) {
      if (customer.state !== "waiting") continue;
      customer.enter = Math.max(0, customer.enter - step * 5);
      customer.glow = Math.max(0, customer.glow - step * 2);
      if (!frozen) customer.patience -= step;
      if (customer.patience <= 0) {
        customer.patience = 0;
        customer.state = "angry";
        customer.stateAt = this.time;
        this.combo = 0;
        this._releaseStation(customer);
        this._banner("😤 SE FUE UN CLIENTE", "#ff6b9a", "combo perdido");
      }
    }

    const done = this.customers.filter(
      (customer) =>
        (customer.state === "served" || customer.state === "angry") &&
        this.time - customer.stateAt > 1.15
    );
    for (const customer of done) {
      this.customers = this.customers.filter((item) => item !== customer);
      this._cleanup(customer);
    }
  }

  _updateStations(step) {
    const speed = (this.boostUntil > this.time ? 1.8 : 1) * (this.helperUntil > this.time ? 1.5 : 1);
    for (const station of this.stations) {
      if (station.ready) {
        const customer = this._customerFor(station);
        if (customer && this.time >= station.readyAt + 0.45) {
          this._serve(customer, station);
        } else if (!customer && this.time >= station.discardAt) {
          this._discard(station);
        }
        continue;
      }
      if (station.cooking) {
        station.progress += (step * speed) / station.dish.time;
        if (station.progress >= 1) {
          station.progress = 1;
          station.cooking = false;
          station.ready = true;
          station.readyAt = this.time;
          station.discardAt = this.time + 2.8;
          this._ring(station.x + station.w / 2, station.y + 50, "#2ee6a8", 70);
          this._float(station.x + station.w / 2, station.y - 6, "¡LISTO!", "#2ee6a8", 9);
        }
        continue;
      }
      const candidate = this.customers.find(
        (customer) =>
          customer.state === "waiting" && !customer.station && customer.dish.station === station.id
      );
      if (candidate) this._startStation(station, candidate);
    }
  }

  _startStation(station, customer) {
    station.cooking = true;
    station.ready = false;
    station.progress = 0;
    station.dish = customer.dish;
    station.customerId = customer.id;
    customer.station = station.id;
    this._fly(
      this._cardCenter(customer),
      this._stationCenter(station),
      customer.dish.icon,
      "#ffd166",
      20,
      0.45
    );
  }

  _customerFor(station) {
    const assigned = this.customers.find(
      (customer) => customer.id === station.customerId && customer.state === "waiting"
    );
    if (assigned) return assigned;
    return this.customers.find(
      (customer) =>
        customer.state === "waiting" &&
        !customer.station &&
        customer.dish.id === station.dish?.id
    );
  }

  _serve(customer, station) {
    const ratio = customer.maxPatience ? customer.patience / customer.maxPatience : 0;
    const tip = customer.dish.price + Math.round(ratio * 6) + Math.min(12, this.combo * 2);
    this.coins += tip;
    this.served += 1;
    this.combo += 1;
    this.bestCombo = Math.max(this.bestCombo, this.combo);
    customer.state = "served";
    customer.stateAt = this.time;
    customer.station = null;
    this._fly(
      this._stationCenter(station),
      this._cardCenter(customer),
      customer.dish.icon,
      "#ffd166",
      24,
      0.35
    );
    this._coins(this._cardCenter(customer).x, this._cardCenter(customer).y - 10, 7);
    this._float(this._cardCenter(customer).x, 190, `+${tip} 🪙`, "#ffd166", 13);
    this._resetStation(station);
  }

  _discard(station) {
    this._float(station.x + station.w / 2, station.y + 10, "🥲 se enfrió", "#c9a98f", 8);
    this._resetStation(station);
  }

  _resetStation(station) {
    station.cooking = false;
    station.ready = false;
    station.progress = 0;
    station.dish = null;
    station.customerId = null;
    station.readyAt = 0;
    station.discardAt = 0;
  }

  _releaseStation(customer) {
    const station = this.stations.find((item) => item.customerId === customer.id);
    if (station) this._resetStation(station);
    customer.station = null;
  }

  _cleanup(customer) {
    this.known.delete(customer.id);
    this._releaseStation(customer);
  }

  _cardCenter(customer) {
    const index = this.customers.indexOf(customer);
    if (index < 0) return { x: VW / 2, y: CARD_Y + CARD_H / 2 };
    return {
      x: CARD_X0 + index * (CARD_W + CARD_GAP) + CARD_W / 2,
      y: CARD_Y + CARD_H / 2,
    };
  }

  _stationCenter(station) {
    return { x: station.x + station.w / 2, y: station.y + 50 };
  }

  _updateChef(step) {
    let targetX = VW / 2;
    const ready = this.stations.find((station) => station.ready);
    const cooking = this.stations.filter((station) => station.cooking && !station.ready);
    if (ready) {
      targetX = ready.x + ready.w / 2;
    } else if (cooking.length) {
      const hottest = cooking.reduce((best, station) =>
        station.progress > best.progress ? station : best
      );
      targetX = hottest.x + hottest.w / 2;
    }
    const dx = targetX - this.chef.x;
    this.chef.x += dx * Math.min(1, step * 3.5);
    this.chef.moving = Math.abs(dx) > 1.5;
    this.chef.walk += step * (this.chef.moving ? 10 : 2);
  }

  _updateEffects(step) {
    for (const flyer of this.flyers) flyer.t += step / flyer.duration;
    this.flyers = this.flyers.filter((flyer) => flyer.t < 1);

    for (const ring of this.rings) {
      ring.life -= step;
      ring.r += (ring.maxR * step) / ring.maxLife;
    }
    this.rings = this.rings.filter((ring) => ring.life > 0);

    for (const particle of this.particles) {
      particle.life -= step;
      particle.x += particle.vx * step;
      particle.y += particle.vy * step;
      particle.vy += particle.gravity * step;
    }
    this.particles = this.particles.filter((particle) => particle.life > 0);

    for (const floater of this.floaters) {
      floater.life -= step;
      floater.y += floater.vy * step;
      floater.vy *= 0.985;
    }
    this.floaters = this.floaters.filter((floater) => floater.life > 0);
  }

  _draw() {
    if (!this.hud) return;
    const ctx = this.hud.ctx;
    const { x, y, s } = this.stage;
    this.hud.clear();
    ctx.fillStyle = "#07060a";
    ctx.fillRect(0, 0, this.hud.width, this.hud.height);
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(s, s);
    ctx.beginPath();
    ctx.rect(0, 0, VW, VH);
    ctx.clip();

    this._drawBackground(ctx);
    this._drawTopBar(ctx);
    this._drawKitchen(ctx);
    this._drawCustomers(ctx);
    this._drawChef(ctx);
    this._drawBubble(ctx);
    this._drawEffects(ctx);
    this._drawBanner(ctx);
    if (this.flash && this.flash.until > this.time) {
      const alpha = 0.1 * ((this.flash.until - this.time) / 0.3);
      ctx.globalAlpha = Math.max(0, alpha);
      ctx.fillStyle = this.flash.color;
      ctx.fillRect(0, 0, VW, VH);
      ctx.globalAlpha = 1;
    }
    this._drawLegend(ctx);
    if (this.showHelp) this._drawHelp(ctx);
    if (this.closing) this._drawClosing(ctx);

    ctx.restore();
  }

  _drawBackground(ctx) {
    const background = ctx.createLinearGradient(0, 0, 0, VH);
    background.addColorStop(0, "#1c0e09");
    background.addColorStop(0.46, "#2a1710");
    background.addColorStop(1, "#120a08");
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, VW, VH);

    const glow = ctx.createRadialGradient(202, 230, 20, 202, 230, 310);
    glow.addColorStop(0, "rgba(255, 138, 61, 0.18)");
    glow.addColorStop(1, "rgba(255, 138, 61, 0)");
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, VW, 500);

    ctx.strokeStyle = "rgba(255, 190, 130, 0.045)";
    ctx.lineWidth = 1;
    for (let tileX = 0; tileX <= VW; tileX += 36) {
      ctx.beginPath();
      ctx.moveTo(tileX, 72);
      ctx.lineTo(tileX, 452);
      ctx.stroke();
    }
    for (let tileY = 72; tileY <= 452; tileY += 28) {
      ctx.beginPath();
      ctx.moveTo(0, tileY);
      ctx.lineTo(VW, tileY);
      ctx.stroke();
    }

    for (const lampX of [60, 202, 344]) {
      ctx.strokeStyle = "rgba(255, 220, 170, 0.16)";
      ctx.beginPath();
      ctx.moveTo(lampX, 0);
      ctx.lineTo(lampX, 56);
      ctx.stroke();
      const lampGlow = ctx.createRadialGradient(lampX, 62, 2, lampX, 62, 30);
      lampGlow.addColorStop(0, "rgba(255, 220, 150, 0.35)");
      lampGlow.addColorStop(1, "rgba(255, 220, 150, 0)");
      ctx.fillStyle = lampGlow;
      ctx.fillRect(lampX - 30, 32, 60, 60);
      ctx.beginPath();
      ctx.arc(lampX, 62, 5, 0, Math.PI * 2);
      ctx.fillStyle = "#ffd9a0";
      ctx.fill();
    }

    const counter = ctx.createLinearGradient(0, 452, 0, 548);
    counter.addColorStop(0, "#5a3220");
    counter.addColorStop(1, "#2c1810");
    ctx.fillStyle = counter;
    ctx.fillRect(0, 452, VW, 96);
    ctx.fillStyle = "#8a4b2a";
    ctx.fillRect(0, 452, VW, 5);
    ctx.fillStyle = "rgba(255, 200, 150, 0.2)";
    ctx.fillRect(0, 457, VW, 1.5);
    ctx.strokeStyle = "rgba(0, 0, 0, 0.18)";
    for (let grain = 0; grain < 12; grain += 1) {
      const grainY = 470 + grain * 6;
      ctx.beginPath();
      ctx.moveTo(20 + (grain % 3) * 40, grainY);
      ctx.lineTo(VW - 20, grainY + 2);
      ctx.stroke();
    }

    for (const plateX of [70, 202, 334]) {
      ctx.beginPath();
      ctx.ellipse(plateX, 486, 24, 7, 0, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(0, 0, 0, 0.22)";
      ctx.fill();
      ctx.beginPath();
      ctx.ellipse(plateX, 483, 23, 6, 0, 0, Math.PI * 2);
      ctx.fillStyle = "#e6d2b8";
      ctx.fill();
      ctx.beginPath();
      ctx.ellipse(plateX, 482, 14, 3.5, 0, 0, Math.PI * 2);
      ctx.fillStyle = "#cdb69c";
      ctx.fill();
    }

    const vignette = ctx.createLinearGradient(0, 0, 0, VH);
    vignette.addColorStop(0, "rgba(0, 0, 0, 0.25)");
    vignette.addColorStop(0.2, "rgba(0, 0, 0, 0)");
    vignette.addColorStop(0.85, "rgba(0, 0, 0, 0)");
    vignette.addColorStop(1, "rgba(0, 0, 0, 0.5)");
    ctx.fillStyle = vignette;
    ctx.fillRect(0, 0, VW, VH);
  }

  _drawTopBar(ctx) {
    const bar = ctx.createLinearGradient(0, 0, 0, 80);
    bar.addColorStop(0, "rgba(10, 6, 5, 0.97)");
    bar.addColorStop(0.7, "rgba(10, 6, 5, 0.72)");
    bar.addColorStop(1, "rgba(10, 6, 5, 0)");
    ctx.fillStyle = bar;
    ctx.fillRect(0, 0, VW, 80);

    this._text("COCINA LIVE", 16, 22, 17, "#fff4e6", { weight: 800 });
    this._text("JOIN = pedido · se cocina solo", 16, 39, 7.6, "#c9a98f");
    this._text(`🪙 ${this.coins}`, 389, 21, 12.5, "#ffd166", { align: "right", weight: 800 });
    this._text(`⏱ ${this._formatTime(this.shiftLeft)}`, 389, 38, 9, "#c9a98f", {
      align: "right",
    });

    if (this.combo > 1) {
      const label = `🔥 x${this.combo}`;
      const width = Math.max(46, ctx.measureText(label).width + 16);
      roundRect(ctx, 14, 47, width, 17, 8.5, "rgba(255, 138, 61, 0.18)", "rgba(255, 138, 61, 0.5)");
      this._text(label, 22, 55.5, 8.5, "#ffd166", { weight: 800 });
    }
    if (this.pending.length) {
      this._text(`+${this.pending.length} en fila`, 389, 53, 7.5, "#c9a98f", { align: "right" });
    }

    ctx.fillStyle = "rgba(255, 255, 255, 0.08)";
    ctx.fillRect(0, 70, VW, 2);
    ctx.fillStyle = "#ff8a3d";
    ctx.fillRect(0, 70, (VW * this.shiftLeft) / SHIFT_SECONDS, 2);
  }

  _drawCustomers(ctx) {
    if (!this.customers.length) {
      this._text("Esperando clientes…", 202, 118, 12, "#d8bda6", {
        align: "center",
        weight: 700,
      });
      this._text("Cada JOIN crea un pedido", 202, 136, 8.4, "#9b8270", { align: "center" });
      this._emoji("👀", 202, 160, 22, 0.65);
      return;
    }

    this.customers.slice(0, MAX_CUSTOMERS).forEach((customer, index) => {
      const x = CARD_X0 + index * (CARD_W + CARD_GAP);
      const centerX = x + CARD_W / 2;
      const enter = customer.enter || 0;
      const scale = 0.86 + 0.14 * (1 - enter);
      const alpha = 0.55 + 0.45 * (1 - enter);
      ctx.save();
      ctx.globalAlpha = alpha;

      ctx.beginPath();
      ctx.moveTo(centerX - 7, CARD_Y + CARD_H);
      ctx.lineTo(centerX, CARD_Y + CARD_H + 7);
      ctx.lineTo(centerX + 7, CARD_Y + CARD_H);
      ctx.closePath();
      ctx.fillStyle = "#f8ead6";
      ctx.fill();

      ctx.translate(centerX, CARD_Y + CARD_H / 2);
      ctx.scale(scale, scale);
      ctx.translate(-centerX, -(CARD_Y + CARD_H / 2));

      ctx.shadowColor = "rgba(0, 0, 0, 0.35)";
      ctx.shadowBlur = 8;
      roundRect(
        ctx,
        x,
        CARD_Y,
        CARD_W,
        CARD_H,
        12,
        "#f8ead6",
        customer.gold ? "#ffd166" : "rgba(64, 37, 23, 0.2)",
        customer.gold ? 2 : 1
      );
      ctx.shadowBlur = 0;

      if (customer.glow > 0) {
        ctx.globalAlpha = alpha * clamp(customer.glow, 0, 1);
        roundRect(ctx, x - 1, CARD_Y - 1, CARD_W + 2, CARD_H + 2, 13, null, "#ffd166", 2);
        ctx.globalAlpha = alpha;
      }

      const hue = hash(customer.id) % 360;
      ctx.beginPath();
      ctx.arc(x + 18, CARD_Y + 26, 13, 0, Math.PI * 2);
      ctx.fillStyle = `hsl(${hue}, 62%, 52%)`;
      ctx.fill();
      this._text(
        (customer.nickname.trim().charAt(0) || "?").toUpperCase(),
        x + 18,
        CARD_Y + 27,
        10,
        "#ffffff",
        { align: "center", weight: 800 }
      );

      this._text(truncate(customer.nickname, 7), x + 34, CARD_Y + 17, 8.2, "#402517", {
        weight: 800,
        maxWidth: 47,
      });
      this._emoji(customer.dish.icon, x + 70, CARD_Y + 26, 22);
      this._text(`quiere ${customer.dish.name}`, x + 8, CARD_Y + 51, 7.2, "#6b4a35", {
        maxWidth: 72,
      });

      roundRect(ctx, x + 8, CARD_Y + 68, 70, 5, 2.5, "rgba(64, 37, 23, 0.16)");
      const ratio = customer.maxPatience
        ? clamp(customer.patience / customer.maxPatience, 0, 1)
        : 0;
      const color = ratio > 0.55 ? "#2ee6a8" : ratio > 0.3 ? "#ffd166" : "#ff5c7a";
      roundRect(ctx, x + 8, CARD_Y + 68, Math.max(4, 70 * ratio), 5, 2.5, color);

      if (customer.state === "served") {
        ctx.fillStyle = "rgba(46, 230, 168, 0.28)";
        ctx.fillRect(x + 1, CARD_Y + 1, CARD_W - 2, CARD_H - 2);
        this._emoji("✅", centerX, CARD_Y + 32, 18);
        this._text("¡GRACIAS!", centerX, CARD_Y + 58, 9, "#1f7a55", {
          align: "center",
          weight: 800,
        });
      } else if (customer.state === "angry") {
        ctx.fillStyle = "rgba(255, 92, 122, 0.26)";
        ctx.fillRect(x + 1, CARD_Y + 1, CARD_W - 2, CARD_H - 2);
        this._emoji("😤", centerX, CARD_Y + 40, 20);
        this._text("SE FUE", centerX, CARD_Y + 62, 8, "#a01f3c", {
          align: "center",
          weight: 800,
        });
      } else {
        this._text(
          customer.station ? "en cocina…" : "esperando",
          x + 8,
          CARD_Y + 83,
          6.8,
          "#8f6a50"
        );
      }
      if (customer.gold) this._emoji("⭐", x + 76, CARD_Y + 8, 10);
      ctx.restore();
    });
  }

  _drawKitchen(ctx) {
    this._text("COCINA", 16, 200, 9.5, "#c9a98f", { weight: 800 });
    this._text("4 estaciones · automático", 389, 200, 7.5, "#8f7a6a", { align: "right" });

    for (const station of this.stations) {
      const centerX = station.x + station.w / 2;
      if (station.ready) {
        ctx.shadowColor = "rgba(46, 230, 168, 0.6)";
        ctx.shadowBlur = 12;
      }
      roundRect(
        ctx,
        station.x,
        station.y,
        station.w,
        station.h,
        12,
        "rgba(20, 12, 10, 0.9)",
        station.ready ? "#2ee6a8" : "rgba(255, 190, 130, 0.16)"
      );
      ctx.shadowBlur = 0;
      ctx.fillStyle = station.color;
      ctx.globalAlpha = 0.7;
      ctx.fillRect(station.x + 10, station.y + 6, station.w - 20, 3);
      ctx.globalAlpha = 1;
      this._emoji(station.icon, station.x + 13, station.y + 20, 14);
      this._text(station.name, station.x + 27, station.y + 20, 7, "#e8d4c0", {
        weight: 700,
        maxWidth: 52,
      });

      if (station.ready) {
        this._emoji(station.dish.icon, centerX, station.y + 52, 28);
        this._text("LISTO", centerX, station.y + 86, 6.8, "#2ee6a8", {
          align: "center",
          weight: 800,
        });
      } else if (station.cooking) {
        this._emoji(station.dish.icon, centerX, station.y + 50, 26);
        this._text(
          `${Math.max(0, Math.ceil((1 - station.progress) * station.dish.time))}s`,
          centerX,
          station.y + 73,
          6.8,
          "#c9a98f",
          { align: "center" }
        );
      } else {
        ctx.beginPath();
        ctx.ellipse(centerX, station.y + 54, 20, 5, 0, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(255, 240, 220, 0.16)";
        ctx.fill();
        this._text("libre", centerX, station.y + 78, 6.8, "#8f7a6a", { align: "center" });
      }

      if (station.cooking || station.ready) {
        roundRect(ctx, station.x + 8, station.y + 80, station.w - 16, 5, 2.5, "rgba(255,255,255,0.1)");
        const color = station.ready ? "#2ee6a8" : station.color;
        roundRect(
          ctx,
          station.x + 8,
          station.y + 80,
          Math.max(4, (station.w - 16) * station.progress),
          5,
          2.5,
          color
        );
        for (let steam = 0; steam < 2; steam += 1) {
          const progress = (this.time * 0.7 + steam * 0.5 + station.x * 0.01) % 1;
          ctx.globalAlpha = 0.16 * (1 - progress);
          ctx.beginPath();
          ctx.arc(
            centerX + Math.sin(this.time * 2 + steam) * 5,
            station.y + 42 - progress * 26,
            4 + progress * 3,
            0,
            Math.PI * 2
          );
          ctx.fillStyle = "#fff4e6";
          ctx.fill();
        }
        ctx.globalAlpha = 1;
      }
    }
  }

  _drawChef(ctx) {
    ctx.save();
    ctx.translate(this.chef.x, this.chef.y);

    ctx.beginPath();
    ctx.ellipse(0, 58, 26, 6, 0, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(0, 0, 0, 0.35)";
    ctx.fill();

    const swing = this.chef.moving ? Math.sin(this.chef.walk) * 5 : 0;
    ctx.strokeStyle = "#3a2318";
    ctx.lineWidth = 7;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(-8, 28);
    ctx.lineTo(-9, 50 + swing);
    ctx.moveTo(8, 28);
    ctx.lineTo(9, 50 - swing);
    ctx.stroke();
    ctx.fillStyle = "#21140f";
    ctx.beginPath();
    ctx.ellipse(-10, 53 + swing, 7, 3, 0, 0, Math.PI * 2);
    ctx.ellipse(10, 53 - swing, 7, 3, 0, 0, Math.PI * 2);
    ctx.fill();

    roundRect(ctx, -23, -20, 46, 50, 12, "#f8ead6");
    roundRect(ctx, -18, 0, 36, 32, 8, "#ff8a3d");
    ctx.strokeStyle = "rgba(255, 255, 255, 0.55)";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(-14, 8);
    ctx.lineTo(14, 8);
    ctx.stroke();

    ctx.strokeStyle = "#f2c9a0";
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(-21, -10);
    ctx.lineTo(-32, 8);
    ctx.moveTo(21, -10);
    ctx.lineTo(32, 5);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(-33, 9, 4, 0, Math.PI * 2);
    ctx.arc(33, 6, 4, 0, Math.PI * 2);
    ctx.fillStyle = "#f2c9a0";
    ctx.fill();

    ctx.beginPath();
    ctx.ellipse(36, 8, 9, 5, -0.25, 0, Math.PI * 2);
    ctx.fillStyle = "#2b2b2b";
    ctx.fill();
    ctx.strokeStyle = "#4a4a4a";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(42, 6);
    ctx.lineTo(49, 3);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(0, -36, 15, 0, Math.PI * 2);
    ctx.fillStyle = "#f2c9a0";
    ctx.fill();
    ctx.beginPath();
    ctx.arc(-14, -34, 3, 0, Math.PI * 2);
    ctx.fillStyle = "#e8b98c";
    ctx.fill();

    roundRect(ctx, -18, -58, 36, 10, 4, "#fffaf0");
    ctx.beginPath();
    ctx.arc(-11, -62, 8, 0, Math.PI * 2);
    ctx.arc(0, -66, 9, 0, Math.PI * 2);
    ctx.arc(11, -62, 8, 0, Math.PI * 2);
    ctx.fillStyle = "#fffaf0";
    ctx.fill();

    ctx.fillStyle = "#3a2318";
    ctx.beginPath();
    ctx.arc(-5, -37, 1.6, 0, Math.PI * 2);
    ctx.arc(5, -37, 1.6, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#3a2318";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    if (this.closing) {
      ctx.arc(0, -27, 5, Math.PI * 1.15, Math.PI * 1.85);
    } else {
      ctx.arc(0, -31, 5, 0.15 * Math.PI, 0.85 * Math.PI);
    }
    ctx.stroke();

    roundRect(ctx, -10, -4, 20, 10, 3, "#fff4e6");
    this._text("CHEF", 0, 1, 5.2, "#8a4b2a", { align: "center", weight: 800 });

    if (this.helperUntil > this.time) {
      this._emoji("🧑‍🍳", -44, -6, 20, 0.95);
    }
    ctx.restore();
  }

  _drawBubble(ctx) {
    if (!this.chefBubble || this.time >= this.chefBubble.until) return;
    const lines = this._wrap(this.chefBubble.text, 27).slice(0, 2);
    const width = 168;
    const height = 18 + lines.length * 11;
    const x = clamp(this.chef.x - 24, 12, VW - width - 12);
    const y = 286;
    roundRect(ctx, x, y, width, height, 10, "#fff4e6", "rgba(64, 37, 23, 0.2)");
    ctx.beginPath();
    ctx.moveTo(x + 28, y + height);
    ctx.lineTo(x + 36, y + height + 7);
    ctx.lineTo(x + 44, y + height);
    ctx.closePath();
    ctx.fillStyle = "#fff4e6";
    ctx.fill();
    lines.forEach((line, index) => {
      this._text(line, x + 10, y + 13 + index * 11, 7.4, "#402517", { maxWidth: width - 20 });
    });
  }

  _drawEffects(ctx) {
    for (const ring of this.rings) {
      ctx.globalAlpha = Math.max(0, ring.life / ring.maxLife);
      ctx.strokeStyle = ring.color;
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.arc(ring.x, ring.y, ring.r, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    for (const flyer of this.flyers) {
      const t = clamp(flyer.t, 0, 1);
      const x = flyer.from.x + (flyer.to.x - flyer.from.x) * t;
      const y =
        flyer.from.y + (flyer.to.y - flyer.from.y) * t - Math.sin(t * Math.PI) * 32;
      ctx.globalAlpha = 1 - t * 0.25;
      this._emoji(flyer.char, x, y, flyer.size);
    }
    ctx.globalAlpha = 1;

    for (const particle of this.particles) {
      ctx.globalAlpha = Math.max(0, particle.life / particle.maxLife);
      if (particle.char) {
        this._emoji(particle.char, particle.x, particle.y, particle.size);
      } else {
        ctx.fillStyle = particle.color;
        ctx.fillRect(particle.x, particle.y, particle.size, particle.size);
      }
    }
    ctx.globalAlpha = 1;

    for (const floater of this.floaters) {
      ctx.globalAlpha = Math.max(0, floater.life / floater.maxLife);
      this._text(floater.text, floater.x, floater.y + 1, floater.size, "rgba(0, 0, 0, 0.55)", {
        align: "center",
        weight: 800,
        maxWidth: 330,
      });
      this._text(floater.text, floater.x, floater.y, floater.size, floater.color, {
        align: "center",
        weight: 800,
        maxWidth: 330,
      });
    }
    ctx.globalAlpha = 1;
  }

  _drawBanner(ctx) {
    const banner = this.banner;
    if (!banner || this.time >= banner.until) return;
    const text = banner.sub ? `${banner.text} · ${banner.sub}` : banner.text;
    const width = Math.min(340, ctx.measureText(text).width + 28);
    const x = (VW - width) / 2;
    const y = 176;
    const alpha = Math.min(1, (banner.until - this.time) / 0.35);
    ctx.globalAlpha = alpha;
    roundRect(ctx, x, y, width, 18, 9, "rgba(12, 8, 8, 0.9)", banner.color);
    this._text(text, VW / 2, y + 9.5, 9.2, banner.color, { align: "center", weight: 800 });
    ctx.globalAlpha = 1;
  }

  _legendEntries() {
    const map =
      this.giftMap && Object.keys(this.giftMap).length ? this.giftMap : DEFAULT_GIFTS;
    const entries = Object.entries(map).map(([gift, action]) => ({
      gift,
      action,
      info: ACTION_INFO[action] || ACTION_INFO.default,
      icon: GIFT_ICONS[String(gift).toLowerCase()] || "🎁",
    }));
    return { entries: entries.slice(0, 6), extra: Math.max(0, entries.length - 6) };
  }

  _drawLegend(ctx) {
    const { entries, extra } = this._legendEntries();
    roundRect(
      ctx,
      12,
      LEGEND_Y,
      VW - 24,
      LEGEND_H,
      14,
      "rgba(10, 7, 8, 0.92)",
      "rgba(255, 190, 130, 0.2)"
    );

    this._text("🎁 REGALOS · QUÉ HACEN", 22, LEGEND_Y + 18, 10.5, "#ffd166", {
      weight: 800,
    });
    this._text(
      this.giftMap && Object.keys(this.giftMap).length ? "según tu mapeo" : "mapeo por defecto",
      390,
      LEGEND_Y + 18,
      7,
      "#8f7a6a",
      { align: "right" }
    );

    entries.forEach((entry, index) => {
      const column = Math.floor(index / 3);
      const row = index % 3;
      const x = 24 + column * 184;
      const y = LEGEND_Y + 38 + row * 36;
      this._emoji(entry.icon, x + 2, y + 1, 15);
      this._text(truncate(entry.gift, 11), x + 20, y - 5, 8.3, "#fff4e6", {
        weight: 800,
        maxWidth: 78,
      });
      this._text(
        `${entry.info.label} · ${entry.info.desc}`,
        x + 20,
        y + 8,
        7.1,
        entry.info.color,
        { maxWidth: 158 }
      );
    });

    this._text(extra ? `+${extra} regalo${extra === 1 ? "" : "s"} más` : "H = ayuda", 390, LEGEND_Y + 148, 7, "#8f7a6a", {
      align: "right",
    });
  }

  _drawClosing(ctx) {
    ctx.fillStyle = "rgba(0, 0, 0, 0.7)";
    ctx.fillRect(0, 0, VW, VH);
    roundRect(ctx, 30, 216, VW - 60, 250, 18, "rgba(18, 11, 9, 0.98)", "rgba(255, 209, 102, 0.5)");
    this._emoji("🏁", VW / 2, 258, 34);
    this._text("TURNO COMPLETADO", VW / 2, 298, 17, "#fff4e6", {
      align: "center",
      weight: 800,
    });
    this._text(`Serviste ${this.lastShift.served} pedidos`, VW / 2, 326, 11, "#c9a98f", {
      align: "center",
    });
    this._text(`🪙 ${this.lastShift.coins}`, VW / 2, 352, 16, "#ffd166", {
      align: "center",
      weight: 800,
    });
    this._text(`Mejor combo x${this.lastShift.bestCombo}`, VW / 2, 376, 9.5, "#9ad7ff", {
      align: "center",
    });
    this._text(`Récord 🪙 ${this.bestCoins} · ${this.bestServed} pedidos`, VW / 2, 392, 8.5, "#8f7a6a", {
      align: "center",
    });
    const remaining = Math.max(0, Math.ceil(CLOSING_SECONDS - (this.time - this.closingAt)));
    this._text(`Nuevo turno en ${remaining}s`, VW / 2, 418, 10, "#8f7a6a", {
      align: "center",
    });
    this._text("El próximo turno empieza solo", VW / 2, 438, 8, "#6f5b4d", {
      align: "center",
    });
  }

  _drawHelp(ctx) {
    ctx.fillStyle = "rgba(0, 0, 0, 0.72)";
    ctx.fillRect(0, 0, VW, VH);
    roundRect(ctx, 24, 76, VW - 48, 500, 18, "rgba(18, 11, 9, 0.98)", "rgba(255, 190, 130, 0.35)");
    this._emoji("📖", VW / 2, 112, 28);
    this._text("CÓMO JUEGA EL CHAT", VW / 2, 146, 15, "#fff4e6", {
      align: "center",
      weight: 800,
    });
    const lines = [
      ["👋", "Cada JOIN entra con un pedido aleatorio."],
      ["🍳", "Las 4 estaciones cocinan solas; el chef se mueve."],
      ["⏳", "Si la paciencia llega a cero, el cliente se va."],
      ["🎁", "Los regalos aceleran, llenan la sala o dan propina."],
      ["💬", "Un comentario con un plato también crea pedido."],
      ["🍽️", "Servir da monedas, combo y mejor propina."],
    ];
    lines.forEach(([icon, text], index) => {
      const y = 186 + index * 42;
      this._emoji(icon, 52, y, 16);
      this._text(text, 74, y, 9.4, "#d8bda6", { maxWidth: 290 });
    });
    this._text("H para cerrar esta ayuda", VW / 2, 548, 8.5, "#8f7a6a", {
      align: "center",
    });
  }

  _text(text, x, y, size, color, options = {}) {
    const {
      align = "left",
      weight = 600,
      alpha = 1,
      maxWidth = null,
      font = FONT,
    } = options;
    const ctx = this.hud?.ctx;
    if (!ctx) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.fillStyle = color;
    ctx.font = `${weight} ${size}px ${font}`;
    ctx.textAlign = align;
    ctx.textBaseline = "middle";
    if (maxWidth) ctx.fillText(String(text), x, y, maxWidth);
    else ctx.fillText(String(text), x, y);
    ctx.restore();
  }

  _emoji(char, x, y, size, alpha = 1) {
    const ctx = this.hud?.ctx;
    if (!ctx || !char) return;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.font = `${size}px ${EMOJI_FONT}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(char, x, y);
    ctx.restore();
  }

  _formatTime(seconds) {
    const total = Math.max(0, Math.ceil(seconds));
    const minutes = Math.floor(total / 60);
    const rest = total % 60;
    return `${minutes}:${String(rest).padStart(2, "0")}`;
  }

  _wrap(text, limit) {
    const words = String(text || "").split(/\s+/).filter(Boolean);
    const lines = [];
    let current = "";
    for (const word of words) {
      const candidate = current ? `${current} ${word}` : word;
      if (candidate.length > limit && current) {
        lines.push(current);
        current = word;
      } else {
        current = candidate;
      }
      if (lines.length === 2) break;
    }
    if (current && lines.length < 2) lines.push(current);
    return lines.length ? lines : ["…"];
  }
}
