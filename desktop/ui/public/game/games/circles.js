import * as THREE from "three";
import { GameBase } from "./GameBase.js";

export class CirclesGame extends GameBase {
  init() {
    this.circles = new Map();
    this.projectiles = [];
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

  _colorFor(id) {
    let h = 0;
    for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
    return new THREE.Color().setHSL((h % 360) / 360, 0.7, 0.55);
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
    sprite.scale.set(2.2, 2.2, 1);
    const angle = Math.random() * Math.PI * 2;
    const r = 5 + Math.random() * 5;
    sprite.position.set(Math.cos(angle) * r, 1.1, Math.sin(angle) * r);
    sprite.userData = { user };
    this.scene.add(sprite);
    this.circles.set(user.id, sprite);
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

  onResize() {}

  dispose() {
    for (const c of this.circles.values()) this.scene.remove(c);
    for (const p of this.projectiles) this.scene.remove(p);
    this.circles.clear();
    this.projectiles = [];
  }
}
