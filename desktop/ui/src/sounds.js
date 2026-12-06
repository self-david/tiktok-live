// Small Web Audio synth shared by the settings previews. The stream overlay has
// its own copy because it is served as a plain static module.
let ctx = null;

export const SOUND_OPTIONS = [
  { id: "none", label: "Sin sonido" },
  { id: "chime", label: "Campana" },
  { id: "pop", label: "Pop" },
  { id: "coin", label: "Moneda" },
  { id: "cheer", label: "Aplausos" },
  { id: "whoosh", label: "Barrido" },
  { id: "alert", label: "Alerta" },
];

export const ANIMATION_OPTIONS = [
  { id: "confetti", label: "Confeti" },
  { id: "burst", label: "Explosión" },
  { id: "hearts", label: "Corazones" },
  { id: "none", label: "Sin animación" },
];

export function ensureAudio() {
  if (!ctx) {
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (Ctor) ctx = new Ctor();
  }
  if (ctx && ctx.state === "suspended") ctx.resume().catch(() => {});
  return ctx;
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

export function playSound(name, volume = 1, master = 1, muted = false) {
  if (!name || name === "none" || muted) return;
  const player = PLAYERS[name];
  if (!player) return;
  const context = ensureAudio();
  if (!context) return;
  const out = context.createGain();
  out.gain.value = Math.max(0, Math.min(1, volume * master));
  out.connect(context.destination);
  player(context, out);
}
