// Screen-space HUD drawn on top of the 3D canvas.
// A game creates one, draws in update() and disposes it when replaced.
export class Hud {
  constructor() {
    this.canvas = document.createElement("canvas");
    Object.assign(this.canvas.style, {
      position: "fixed",
      inset: "0",
      pointerEvents: "none",
      zIndex: "6",
    });
    document.body.appendChild(this.canvas);
    this.ctx = this.canvas.getContext("2d");
    this.width = 0;
    this.height = 0;
  }

  resize(w, h) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(h * dpr);
    this.canvas.style.width = `${w}px`;
    this.canvas.style.height = `${h}px`;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.width = w;
    this.height = h;
  }

  clear() {
    this.ctx.clearRect(0, 0, this.width, this.height);
  }

  text(text, x, y, options = {}) {
    const {
      size = 12,
      weight = 600,
      color = "#ffffff",
      align = "left",
      alpha = 1,
    } = options;
    const g = this.ctx;
    g.save();
    g.globalAlpha = alpha;
    g.font = `${weight} ${size}px system-ui, -apple-system, "Segoe UI", sans-serif`;
    g.textAlign = align;
    g.textBaseline = "middle";
    g.fillStyle = color;
    g.fillText(text, x, y);
    g.restore();
  }

  panel(x, y, w, h, radius = 12, fill = "rgba(8, 12, 24, 0.66)") {
    const g = this.ctx;
    g.beginPath();
    g.roundRect(x, y, w, h, radius);
    g.fillStyle = fill;
    g.fill();
    g.lineWidth = 1;
    g.strokeStyle = "rgba(140, 170, 255, 0.18)";
    g.stroke();
  }

  bar(x, y, w, h, pct, options = {}) {
    const {
      fill = "#ffca3a",
      background = "rgba(255, 255, 255, 0.12)",
    } = options;
    const g = this.ctx;
    const radius = h / 2;
    g.beginPath();
    g.roundRect(x, y, w, h, radius);
    g.fillStyle = background;
    g.fill();
    const filled = Math.max(0, Math.min(1, pct)) * w;
    if (filled > 0) {
      g.beginPath();
      g.roundRect(x, y, Math.max(filled, h), h, radius);
      g.fillStyle = fill;
      g.fill();
    }
  }

  dispose() {
    this.canvas.remove();
  }
}
