import * as THREE from "three";
import { GameBase } from "./GameBase.js";

const LABEL_FONT = '600 40px system-ui, -apple-system, "Segoe UI", sans-serif';

export class CirclesGame extends GameBase {
  init() {
    this.circles = new Map();
    this.projectiles = [];
    this.portrait = false;
    this.slot = 0;
    this.texLoader = new THREE.TextureLoader();
    this.texLoader.crossOrigin = "anonymous";

    this.scene.add(new THREE.AmbientLight(0xffffff, 0.7));
    const dir = new THREE.DirectionalLight(0xffffff, 0.8);
    dir.position.set(8, 16, 8);
    this.scene.add(dir);

    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(60, 60),
      new THREE.MeshStandardMaterial({ color: 0x0d1324, roughness: 0.9 })
    );
    ground.rotation.x = -Math.PI / 2;
    this.scene.add(ground);
    this.scene.add(new THREE.GridHelper(60, 30, 0x1f2a4a, 0x0a1020));
  }

  _hash(id) {
    let h = 0;
    for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
    return h;
  }

  _colorFor(id) {
    return new THREE.Color().setHSL((this._hash(id) % 360) / 360, 0.7, 0.55);
  }

  // Stable spot per participant: the join order picks the slot, so a resize
  // re-places everyone without shuffling the scene.
  _layout(slot, id) {
    const h = this._hash(id);
    const jitterX = ((h % 100) / 100 - 0.5) * 0.9;
    const jitterZ = (((h >>> 8) % 100) / 100 - 0.5) * 1.2;
    // Golden angle: each new participant lands on a free spot of the ellipse.
    const angle = slot * 2.399963;
    if (this.portrait) {
      // Portrait (9:16): narrow on X, deep on Z, like a phone screen.
      return new THREE.Vector3(
        Math.cos(angle) * 3.3 + jitterX * 0.35,
        1.1,
        Math.sin(angle) * 10.5 + jitterZ * 0.6
      );
    }
    const radius = 5 + ((slot * 7) % 5);
    return new THREE.Vector3(Math.cos(angle) * radius, 1.1, Math.sin(angle) * radius);
  }

  // Nickname pill drawn on a canvas, so it always points at the camera.
  _makeLabel(text) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const fontSize = 40;
    const padX = 24;
    const height = 64;

    const measure = document.createElement("canvas").getContext("2d");
    measure.font = LABEL_FONT;
    const textWidth = Math.ceil(measure.measureText(text).width);
    const width = textWidth + padX * 2;

    const canvas = document.createElement("canvas");
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    const g = canvas.getContext("2d");
    g.scale(dpr, dpr);
    g.font = LABEL_FONT;
    g.textAlign = "center";
    g.textBaseline = "middle";

    const radius = height / 2;
    g.beginPath();
    g.moveTo(radius, 0);
    g.lineTo(width - radius, 0);
    g.arc(width - radius, radius, radius, -Math.PI / 2, Math.PI / 2);
    g.lineTo(radius, height);
    g.arc(radius, radius, radius, Math.PI / 2, -Math.PI / 2);
    g.closePath();
    g.fillStyle = "rgba(6, 11, 24, 0.72)";
    g.fill();
    g.lineWidth = 2;
    g.strokeStyle = "rgba(150, 200, 255, 0.28)";
    g.stroke();

    g.fillStyle = "#ffffff";
    g.fillText(text, width / 2, height / 2 + 1);

    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    const worldHeight = 0.72;
    const sprite = new THREE.Sprite(
      new THREE.SpriteMaterial({ map: texture, transparent: true, depthWrite: false, opacity: 0 })
    );
    sprite.userData.baseScale = new THREE.Vector2(worldHeight * (width / height), worldHeight);
    sprite.scale.set(0, 0, 1);
    return sprite;
  }

  _place(sprite) {
    sprite.position.copy(this._layout(sprite.userData.slot, sprite.userData.user.id));
    const label = sprite.userData.label;
    if (label) label.position.set(sprite.position.x, sprite.position.y + 1.45, sprite.position.z);
  }

  _makeCircle(user) {
    const mat = new THREE.SpriteMaterial({ color: 0xffffff });
    if (user.avatar) {
      mat.map = this.texLoader.load(user.avatar, undefined, undefined, () => {
        // If the image cannot be loaded, keep a colored circle instead.
        mat.map = null;
        mat.color.set(this._colorFor(user.id));
        mat.needsUpdate = true;
      });
    } else {
      mat.color.set(this._colorFor(user.id));
    }
    const sprite = new THREE.Sprite(mat);
    sprite.scale.set(0, 0, 1);

    const name = (user.nickname || "").trim() || "invitado";
    const label = this._makeLabel(name.length > 14 ? name.slice(0, 13) + "…" : name);
    label.userData.ownerId = user.id;

    sprite.userData = { user, label, born: performance.now(), slot: this.slot++ };
    this.scene.add(sprite);
    this.scene.add(label);
    this.circles.set(user.id, sprite);
    this._place(sprite);
    return sprite;
  }

  onEvent(event) {
    if (!event) return;
    const u = event.user || {};
    if (event.kind === "join" && u.id && !this.circles.has(u.id)) {
      this._makeCircle(u);
    }
  }

  onAction(action) {
    if (!action) return;
    const u = action.user || {};
    const shooter = this.circles.get(u.id) || (this.circles.size ? [...this.circles.values()][0] : null);
    if (!shooter) return;
    shooter.userData.pulseAt = performance.now();

    const others = [...this.circles.values()].filter((c) => c !== shooter);
    const target = others.length ? others[Math.floor(Math.random() * others.length)] : null;
    const dir = target
      ? target.position.clone().sub(shooter.position)
      : new THREE.Vector3(0, 0, -1);
    dir.y = 0;
    if (dir.length() < 0.01) dir.set(0, 0, -1);
    dir.normalize();

    const proj = new THREE.Mesh(
      new THREE.SphereGeometry(0.22, 8, 8),
      new THREE.MeshBasicMaterial({ color: 0xffcc33 })
    );
    proj.position.copy(shooter.position);
    proj.position.y += 0.6;
    proj.userData = { vel: dir.clone().multiplyScalar(14), life: 2.0 };
    this.scene.add(proj);
    this.projectiles.push(proj);
  }

  update(dt) {
    const now = performance.now();

    // Pop-in on join and a small bounce on the name when the user shoots.
    for (const circle of this.circles.values()) {
      const d = circle.userData;
      const t = Math.min(1, (now - d.born) / 420);
      const ease = 1 - Math.pow(1 - t, 3);
      circle.scale.set(2.2 * ease, 2.2 * ease, 1);

      const label = d.label;
      if (label) {
        const pulse = d.pulseAt ? Math.max(0, 1 - (now - d.pulseAt) / 450) : 0;
        const k = ease * (1 + 0.3 * pulse);
        label.scale.set(label.userData.baseScale.x * k, label.userData.baseScale.y * k, 1);
        label.material.opacity = Math.min(1, ease * 1.2);
        label.position.set(circle.position.x, circle.position.y + 1.45, circle.position.z);
      }
    }

    const alive = [];
    for (const p of this.projectiles) {
      p.position.addScaledVector(p.userData.vel, dt);
      p.userData.life -= dt;
      if (p.userData.life <= 0 || p.position.length() > 40) {
        this.scene.remove(p);
      } else {
        alive.push(p);
      }
    }
    this.projectiles = alive;
  }

  onResize(w, h) {
    this.portrait = h > w * 1.05;
    for (const circle of this.circles.values()) this._place(circle);
  }

  dispose() {
    for (const c of this.circles.values()) {
      const label = c.userData.label;
      if (label) {
        this.scene.remove(label);
        label.material.map?.dispose();
        label.material.dispose();
      }
      c.material.map?.dispose();
      c.material.dispose();
      this.scene.remove(c);
    }
    for (const p of this.projectiles) this.scene.remove(p);
    this.circles.clear();
    this.projectiles = [];
  }
}
