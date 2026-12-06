import * as THREE from "three";
import { GameBase } from "./GameBase.js";

// Example 3D game: robot arena. Reacts to joins, gifts, comments.
export class RobotArena extends GameBase {
  init() {
    this.robots = new Map(); // userId -> mesh group
    this.enemies = [];
    this.particles = [];
    this.waveTimer = 0;
    this.danceTargets = new Set();

    // Lights
    this.scene.add(new THREE.AmbientLight(0x6688cc, 0.6));
    const dir = new THREE.DirectionalLight(0xffffff, 1.0);
    dir.position.set(10, 20, 10);
    this.scene.add(dir);

    // Ground
    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(60, 60),
      new THREE.MeshStandardMaterial({ color: 0x1a2240, roughness: 0.9 })
    );
    ground.rotation.x = -Math.PI / 2;
    this.scene.add(ground);
    const grid = new THREE.GridHelper(60, 30, 0x2a3350, 0x141a2b);
    this.scene.add(grid);

    // Camera base
    this.camBase = { x: 0, y: 18, z: 22 };
  }

  _colorFor(id) {
    let h = 0; for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
    return new THREE.Color().setHSL((h % 360) / 360, 0.7, 0.55);
  }

  _makeRobot(user) {
    const g = new THREE.Group();
    const col = this._colorFor(user.id);
    const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.6, 1.2, 8, 16), new THREE.MeshStandardMaterial({ color: col }));
    body.position.y = 1.2;
    g.add(body);
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.5, 16, 16), new THREE.MeshStandardMaterial({ color: 0xf2f2f2 }));
    head.position.y = 2.3;
    g.add(head);
    // spawn position around circle
    const angle = Math.random() * Math.PI * 2;
    const r = 6 + Math.random() * 4;
    g.position.set(Math.cos(angle) * r, 0, Math.sin(angle) * r);
    g.userData = { user, baseY: 0, dance: 0, hp: 100 };
    this.scene.add(g);
    return g;
  }

  onEvent(event) {
    if (!event) return;
    const u = event.user || {};
    if (event.kind === "join") {
      if (!this.robots.has(u.id)) {
        const robot = this._makeRobot(u);
        this.robots.set(u.id, robot);
      }
    }
    if (event.kind === "comment") {
      const text = (event.data && event.data.text) || "";
      if (/coreograf/i.test(text)) {
        const r = this.robots.get(u.id);
        if (r) r.userData.dance = 2.5;
      }
    }
    if (event.kind === "like") {
      // small cheer
      const r = this.robots.get(u.id);
      if (r) this._spawnBurst(r.position.clone(), 0xffff66, 8);
    }
  }

  onAction(action) {
    if (!action) return;
    const a = action.name;
    const u = action.user || {};
    const robot = this.robots.get(u.id) || (this.robots.size ? [...this.robots.values()][0] : null);

    if (a === "burst") {
      const pos = robot ? robot.position.clone() : new THREE.Vector3(0, 1, 0);
      pos.y += 1;
      this._spawnBurst(pos, 0xff66aa, 24);
      // push enemies
      for (const e of this.enemies) {
        const d = e.position.distanceTo(pos);
        if (d < 8) {
          const dir = e.position.clone().sub(pos).normalize();
          e.position.addScaledVector(dir, (8 - d) * 0.6);
        }
      }
    } else if (a === "shockwave") {
      const pos = robot ? robot.position.clone() : new THREE.Vector3(0, 0, 0);
      this._spawnRing(pos, 0x88aaff);
      for (const e of this.enemies) {
        const d = e.position.distanceTo(pos);
        if (d < 12) e.userData.hp -= 40;
      }
      this._cleanupEnemies();
    } else if (a === "heal") {
      for (const r of this.robots.values()) {
        r.userData.hp = Math.min(100, r.userData.hp + 30);
        this._spawnBurst(r.position.clone().add(new THREE.Vector3(0, 2, 0)), 0x66ff99, 10);
      }
    } else if (a === "spin") {
      if (robot) robot.userData.spin = 2.0;
    } else if (a === "cheer") {
      if (robot) this._spawnBurst(robot.position.clone().add(new THREE.Vector3(0, 2, 0)), 0xffaa33, 12);
    }
  }

  _spawnBurst(pos, color, n) {
    for (let i = 0; i < n; i++) {
      const m = new THREE.Mesh(new THREE.SphereGeometry(0.12, 6, 6), new THREE.MeshBasicMaterial({ color }));
      m.position.copy(pos);
      const vel = new THREE.Vector3((Math.random() - 0.5) * 6, Math.random() * 6 + 2, (Math.random() - 0.5) * 6);
      this.scene.add(m);
      this.particles.push({ mesh: m, vel, life: 1.0 });
    }
  }

  _spawnRing(pos, color = 0x88aaff) {
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.5, 1.0, 48), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.8, side: THREE.DoubleSide }));
    ring.rotation.x = -Math.PI / 2;
    ring.position.copy(pos);
    ring.position.y = 0.05;
    this.scene.add(ring);
    this.particles.push({ mesh: ring, vel: new THREE.Vector3(), life: 1.2, scale: true });
  }

  _cleanupEnemies() {
    const alive = [];
    for (const e of this.enemies) {
      if (e.userData.hp <= 0) {
        this._spawnBurst(e.position.clone().add(new THREE.Vector3(0, 1, 0)), 0xff4444, 16);
        this.scene.remove(e);
      } else alive.push(e);
    }
    this.enemies = alive;
  }

  update(dt) {
    // spawn enemies over time
    this.waveTimer += dt;
    if (this.waveTimer > 3.0) {
      this.waveTimer = 0;
      const e = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.9, 0.9), new THREE.MeshStandardMaterial({ color: 0xff4466 }));
      const angle = Math.random() * Math.PI * 2;
      e.position.set(Math.cos(angle) * 24, 0.45, Math.sin(angle) * 24);
      e.userData = { hp: 60, speed: 1.5 + Math.random() };
      this.scene.add(e);
      this.enemies.push(e);
    }

    // move enemies toward nearest robot
    for (const e of this.enemies) {
      let target = null, best = Infinity;
      for (const r of this.robots.values()) {
        const d = r.position.distanceTo(e.position);
        if (d < best) { best = d; target = r; }
      }
      if (target) {
        const dir = target.position.clone().sub(e.position);
        dir.y = 0; dir.normalize();
        e.position.addScaledVector(dir, e.userData.speed * dt);
        e.rotation.y += dt * 2;
      }
    }

    // robots dance/spin
    for (const r of this.robots.values()) {
      if (r.userData.dance > 0) {
        r.userData.dance -= dt;
        r.position.y = Math.sin(performance.now() * 0.02) * 0.4;
        r.rotation.y += dt * 6;
      } else {
        r.position.y = 0;
      }
      if (r.userData.spin > 0) {
        r.userData.spin -= dt;
        r.rotation.y += dt * 10;
      }
    }

    // particles
    const aliveP = [];
    for (const p of this.particles) {
      p.life -= dt;
      if (p.scale) {
        const s = 1 + (1.2 - p.life) * 6;
        p.mesh.scale.set(s, s, 1);
        p.mesh.material.opacity = Math.max(0, p.life);
      } else {
        p.mesh.position.addScaledVector(p.vel, dt);
        p.vel.y -= 9.8 * dt;
        p.mesh.scale.setScalar(Math.max(0.01, p.life));
      }
      if (p.life <= 0) this.scene.remove(p.mesh);
      else aliveP.push(p);
    }
    this.particles = aliveP;
  }

  onResize(w, h) {
    // nothing special
  }

  dispose() {
    // best-effort cleanup
    for (const r of this.robots.values()) this.scene.remove(r);
    for (const e of this.enemies) this.scene.remove(e);
    for (const p of this.particles) this.scene.remove(p.mesh);
  }
}
