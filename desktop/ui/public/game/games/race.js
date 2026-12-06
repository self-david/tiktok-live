import * as THREE from "three";
import { GameBase } from "./GameBase.js";
import { easeOut, makeLabelSprite, scaleLabel, disposeSprite } from "./labels.js";
import { Hud } from "./hud.js";

// Carrera vertical: cada participante tiene su carril y avanza con cada
// regalo. El primero en llegar a la meta gana y, tras unos segundos, empieza
// otra carrera.
const START_Z = 8;
const FINISH_Z = -8;
const BASE_STEP = 1 / 14;
const BONUS = { shockwave: 0.035, burst: 0.02, spin: 0.02, cheer: 0.01, heal: 0.005 };
const DEFAULT_BONUS = 0.012;
const RESET_MS = 5000;
const MAX_LANES = 6;

export class RaceGame extends GameBase {
  init() {
    this.racers = new Map();
    this.slot = 0;
    this.time = 0;
    this.winner = null;
    this.resetAt = 0;
    this.portrait = false;
    this.sparks = [];
    this.texLoader = new THREE.TextureLoader();
    this.texLoader.crossOrigin = "anonymous";
    this.hud = new Hud();

    this.scene.add(new THREE.AmbientLight(0xffffff, 0.7));
    const light = new THREE.DirectionalLight(0xb9d4ff, 1.1);
    light.position.set(6, 16, 10);
    this.scene.add(light);

    const ground = new THREE.Mesh(
      new THREE.CircleGeometry(16, 48),
      new THREE.MeshStandardMaterial({ color: 0x080d18, roughness: 0.95 })
    );
    ground.rotation.x = -Math.PI / 2;
    this.scene.add(ground);

    this._buildTrack();
  }

  _hash(id) {
    let h = 0;
    for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
    return h;
  }

  _buildTrack() {
    const track = new THREE.Mesh(
      new THREE.PlaneGeometry(9, 18),
      new THREE.MeshStandardMaterial({ color: 0x111a30, roughness: 0.9 })
    );
    track.rotation.x = -Math.PI / 2;
    track.position.set(0, 0.01, 0);
    this.scene.add(track);

    // Checkered finish line drawn on a canvas.
    const checker = document.createElement("canvas");
    checker.width = 128;
    checker.height = 16;
    const g = checker.getContext("2d");
    for (let x = 0; x < 16; x++) {
      for (let y = 0; y < 2; y++) {
        g.fillStyle = (x + y) % 2 ? "#f3f6ff" : "#10182c";
        g.fillRect(x * 8, y * 8, 8, 8);
      }
    }
    const texture = new THREE.CanvasTexture(checker);
    texture.colorSpace = THREE.SRGBColorSpace;
    const finish = new THREE.Mesh(
      new THREE.PlaneGeometry(9, 0.8),
      new THREE.MeshBasicMaterial({ map: texture })
    );
    finish.rotation.x = -Math.PI / 2;
    finish.position.set(0, 0.02, FINISH_Z);
    this.scene.add(finish);

    const glow = new THREE.Mesh(
      new THREE.PlaneGeometry(9, 0.16),
      new THREE.MeshBasicMaterial({ color: 0x35e6a8, transparent: true, opacity: 0.8 })
    );
    glow.rotation.x = -Math.PI / 2;
    glow.position.set(0, 0.03, FINISH_Z + 0.5);
    this.scene.add(glow);

    const start = new THREE.Mesh(
      new THREE.PlaneGeometry(9, 0.12),
      new THREE.MeshBasicMaterial({ color: 0x31416a })
    );
    start.rotation.x = -Math.PI / 2;
    start.position.set(0, 0.02, START_Z);
    this.scene.add(start);

    const meta = makeLabelSprite("META", {
      worldHeight: 0.85,
      background: "rgba(10, 40, 30, 0.8)",
      border: "rgba(53, 230, 168, 0.55)",
      color: "#7dffd0",
    });
    scaleLabel(meta, 1);
    meta.position.set(0, 1.5, FINISH_Z - 0.8);
    this.scene.add(meta);
  }

  _makeRacer(user) {
    // Hue from the slot keeps every lane clearly different; the id adds a
    // small offset so reconnects keep a recognizable tone.
    const hue = (this.slot * 137.508 + (this._hash(user.id) % 25)) % 360;
    const color = new THREE.Color().setHSL(hue / 360, 0.75, 0.55);
    const mesh = new THREE.Mesh(
      new THREE.CapsuleGeometry(0.3, 0.4, 6, 14),
      new THREE.MeshStandardMaterial({
        color,
        emissive: color.clone().multiplyScalar(0.3),
        roughness: 0.4,
        metalness: 0.2,
      })
    );

    const name = (user.nickname || "").trim() || "invitado";
    const label = makeLabelSprite(name.length > 12 ? name.slice(0, 11) + "…" : name, {
      worldHeight: 0.5,
    });
    scaleLabel(label, 1);

    const racer = {
      user,
      mesh,
      label,
      slot: this.slot++,
      progress: 0,
      born: performance.now(),
      movedAt: 0,
    };
    this.scene.add(mesh, label);
    this.racers.set(user.id, racer);
    this._layoutRacers();
    return racer;
  }

  _ordered() {
    return [...this.racers.values()].sort((a, b) => a.slot - b.slot);
  }

  _layoutRacers() {
    const ordered = this._ordered();
    const lanes = Math.max(1, Math.min(MAX_LANES, ordered.length));
    ordered.forEach((racer, index) => {
      const lane = index % lanes;
      const x = (lane - (lanes - 1) / 2) * 1.5;
      const z = START_Z + (FINISH_Z - START_Z) * racer.progress;
      const bob = Math.sin(this.time * 4 + racer.slot) * 0.05;
      racer.mesh.position.set(x, 0.55 + bob, z);
      racer.label.position.set(x, 1.35 + bob, z);
    });
  }

  _randomRacer() {
    const ordered = this._ordered();
    if (!ordered.length) return null;
    return ordered[Math.floor(Math.random() * ordered.length)];
  }

  onEvent(event) {
    if (!event || event.kind !== "join") return;
    const user = event.user || {};
    if (user.id && !this.racers.has(user.id)) this._makeRacer(user);
  }

  onAction(action) {
    if (!action || this.winner) return;
    const user = action.user || {};
    const racer = this.racers.get(user.id) || this._randomRacer();
    if (!racer) return;

    const step = BASE_STEP + (BONUS[action.name] ?? DEFAULT_BONUS);
    racer.progress = Math.min(1, racer.progress + step);
    racer.movedAt = performance.now();
    this._spark(racer.mesh.position, racer.mesh.material.color, 6);

    if (racer.progress >= 1) this._win(racer);
  }

  _win(racer) {
    this.winner = racer;
    this.resetAt = performance.now() + RESET_MS;
    this._spark(new THREE.Vector3(0, 0.8, FINISH_Z), new THREE.Color(0xffd166), 28);
  }

  _spark(origin, color, count) {
    for (let i = 0; i < count; i++) {
      const mesh = new THREE.Mesh(
        new THREE.SphereGeometry(0.07 + Math.random() * 0.06, 6, 6),
        new THREE.MeshBasicMaterial({ color, transparent: true })
      );
      mesh.position.copy(origin);
      this.scene.add(mesh);
      this.sparks.push({
        mesh,
        velocity: new THREE.Vector3(
          (Math.random() - 0.5) * 3,
          1.5 + Math.random() * 2.5,
          (Math.random() - 0.5) * 3
        ),
        life: 0.6,
      });
    }
  }

  _resetRace() {
    this.winner = null;
    this.resetAt = 0;
    for (const racer of this.racers.values()) {
      racer.progress = 0;
      racer.movedAt = 0;
    }
    this._layoutRacers();
  }

  update(dt) {
    this.time += dt;
    const now = performance.now();

    if (this.winner && now > this.resetAt) this._resetRace();

    this._layoutRacers();

    for (const racer of this.racers.values()) {
      const grow = easeOut((now - racer.born) / 400);
      racer.mesh.scale.setScalar(grow);
      scaleLabel(racer.label, grow);

      // The winner does a little victory spin.
      racer.mesh.rotation.y = racer === this.winner ? this.time * 3 : 0;
      if (racer === this.winner) racer.mesh.position.y = 0.8 + Math.abs(Math.sin(this.time * 3)) * 0.5;
    }

    const aliveSparks = [];
    for (const spark of this.sparks) {
      spark.life -= dt;
      if (spark.life <= 0) {
        this.scene.remove(spark.mesh);
        spark.mesh.geometry.dispose();
        spark.mesh.material.dispose();
        continue;
      }
      spark.velocity.y -= 8 * dt;
      spark.mesh.position.addScaledVector(spark.velocity, dt);
      spark.mesh.material.opacity = Math.max(0, spark.life);
      aliveSparks.push(spark);
    }
    this.sparks = aliveSparks;

    this._drawHud();
  }

  _drawHud() {
    const hud = this.hud;
    const w = hud.width;
    const h = hud.height;
    hud.clear();
    if (!w || !h) return;

    const center = w / 2;
    hud.text("CARRERA A LA META", center, 24, { size: 13, align: "center", color: "#9ad7ff", weight: 800 });
    hud.text("Enviá regalos para avanzar · primero en llegar gana", center, 42, {
      size: 10,
      align: "center",
      color: "#8f97b8",
    });

    const ordered = this._ordered();
    const leader = ordered.reduce((best, racer) => (!best || racer.progress > best.progress ? racer : best), null);
    const rowHeight = 22;
    const bottom = h - 96;
    const shown = ordered.slice(-6);
    shown.forEach((racer, index) => {
      const y = bottom - (shown.length - 1 - index) * rowHeight;
      const name = (racer.user.nickname || racer.user.id || "?").trim();
      const pct = Math.round(racer.progress * 100);
      hud.text(name.length > 10 ? name.slice(0, 9) + "…" : name, 16, y, {
        size: 11,
        color: racer === this.winner ? "#ffd166" : racer === leader ? "#9ad7ff" : "#cfd6ea",
      });
      hud.bar(120, y - 4, Math.max(60, w - 196), 8, racer.progress, {
        fill: `#${racer.mesh.material.color.getHexString()}`,
      });
      hud.text(`${pct}%`, w - 16, y, { size: 10, align: "right", color: "#8f97b8" });
    });

    if (!ordered.length) {
      hud.text("Esperando corredores…", center, h * 0.62, { size: 12, align: "center", color: "#8f97b8" });
    }

    if (this.winner) {
      const name = (this.winner.user.nickname || this.winner.user.id || "?").trim();
      hud.text(`🏆 Gana ${name}`, center, h * 0.24, {
        size: 20,
        align: "center",
        color: "#ffd166",
        weight: 800,
      });
    }
  }

  onResize(w, h) {
    this.portrait = h > w * 1.05;
    this.hud.resize(w, h);
    this._layoutRacers();
  }

  dispose() {
    this.hud.dispose();
    for (const racer of this.racers.values()) {
      racer.mesh.geometry.dispose();
      racer.mesh.material.dispose();
      disposeSprite(this.scene, racer.label);
      this.scene.remove(racer.mesh);
    }
    for (const spark of this.sparks) this.scene.remove(spark.mesh);
    this.racers.clear();
    this.sparks = [];
    this.winner = null;
  }
}
