import * as THREE from "three";
import { GameBase } from "./GameBase.js";
import { easeOut, makeLabelSprite, scaleLabel, disposeSprite } from "./labels.js";
import { Hud } from "./hud.js";

// Cooperativo: entre todos bajan la vida del jefe. Cada nivel el jefe vuelve
// con más vida; al superar el nivel 5 empieza una nueva batalla.
const MAX_LEVEL = 5;
const DAMAGE = { burst: 18, shockwave: 26, spin: 14, cheer: 8, heal: 10 };
const DEFAULT_DAMAGE = 12;
const SHOT_SPEED = 3.6; // fracción del recorrido por segundo
const LEVEL_BANNER_MS = 2200;
const WIN_BANNER_MS = 5000;

const hpFor = (level) => 70 + level * 50;

export class BossBattle extends GameBase {
  init() {
    this.participants = new Map();
    this.slot = 0;
    this.level = 1;
    this.maxHp = hpFor(1);
    this.hp = this.maxHp;
    this.state = "fight";
    this.banner = "";
    this.bannerUntil = 0;
    this.shots = [];
    this.floaters = [];
    this.sparks = [];
    this.time = 0;
    this.flash = 0;
    this.portrait = false;
    this.bossOrigin = new THREE.Vector3(0, 3.2, -1.2);
    this.texLoader = new THREE.TextureLoader();
    this.texLoader.crossOrigin = "anonymous";
    this.hud = new Hud();

    this.scene.add(new THREE.AmbientLight(0xffffff, 0.55));
    const light = new THREE.DirectionalLight(0xbfa6ff, 1.2);
    light.position.set(6, 14, 8);
    this.scene.add(light);

    const ground = new THREE.Mesh(
      new THREE.CircleGeometry(16, 48),
      new THREE.MeshStandardMaterial({ color: 0x0b1020, roughness: 0.95 })
    );
    ground.rotation.x = -Math.PI / 2;
    this.scene.add(ground);
    this.scene.add(new THREE.GridHelper(32, 24, 0x22305c, 0x121a33));

    this.boss = this._buildBoss();
    this.scene.add(this.boss);
  }

  _hash(id) {
    let h = 0;
    for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
    return h;
  }

  _buildBoss() {
    const core = new THREE.Mesh(
      new THREE.IcosahedronGeometry(1.7, 1),
      new THREE.MeshStandardMaterial({
        color: 0x7b2bff,
        emissive: 0x2a0d66,
        emissiveIntensity: 1,
        roughness: 0.35,
        metalness: 0.15,
        flatShading: true,
      })
    );
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(2.5, 0.07, 8, 64),
      new THREE.MeshStandardMaterial({ color: 0xffca3a, emissive: 0x7a5b00 })
    );
    ring.rotation.x = Math.PI / 2.6;
    const glow = new THREE.Sprite(
      new THREE.SpriteMaterial({ color: 0x7b2bff, transparent: true, opacity: 0.16, depthWrite: false })
    );
    glow.scale.set(7, 7, 1);

    const group = new THREE.Group();
    group.add(glow, ring, core);
    group.position.copy(this.bossOrigin);
    group.userData = { core, ring };
    return group;
  }

  _makeParticipant(user) {
    const color = new THREE.Color().setHSL((this._hash(user.id) % 360) / 360, 0.72, 0.55);
    const material = new THREE.SpriteMaterial({ color: color.clone() });
    if (user.avatar) {
      material.map = this.texLoader.load(user.avatar, undefined, undefined, () => {
        material.map = null;
        material.needsUpdate = true;
      });
    }
    const sprite = new THREE.Sprite(material);
    sprite.scale.set(1.5, 1.5, 1);

    const name = (user.nickname || "").trim() || "invitado";
    const label = makeLabelSprite(name.length > 12 ? name.slice(0, 11) + "…" : name, {
      worldHeight: 0.55,
    });
    scaleLabel(label, 1);

    const participant = {
      user,
      sprite,
      label,
      slot: this.slot++,
      born: performance.now(),
    };
    this.scene.add(sprite, label);
    this.participants.set(user.id, participant);
    this._placeParticipant(participant);
    return participant;
  }

  _placeParticipant(participant) {
    const angle = participant.slot * 2.399963 + this.time * 0.18;
    const rx = this.portrait ? 3.2 : 5;
    const rz = this.portrait ? 4.2 : 5;
    const { sprite, label } = participant;
    sprite.position.set(Math.cos(angle) * rx, 1.1, Math.sin(angle) * rz - 1.2);
    label.position.set(sprite.position.x, sprite.position.y + 1.1, sprite.position.z);
  }

  _randomParticipant() {
    if (!this.participants.size) return null;
    const all = [...this.participants.values()];
    return all[Math.floor(Math.random() * all.length)];
  }

  onEvent(event) {
    if (!event || event.kind !== "join") return;
    const user = event.user || {};
    if (user.id && !this.participants.has(user.id)) this._makeParticipant(user);
  }

  onAction(action) {
    if (!action || this.state !== "fight") return;
    const user = action.user || {};
    const shooter = this.participants.get(user.id) || this._randomParticipant();
    if (!shooter) return;

    const damage = DAMAGE[action.name] ?? DEFAULT_DAMAGE;
    const mesh = new THREE.Mesh(
      new THREE.SphereGeometry(0.16, 8, 8),
      new THREE.MeshBasicMaterial({ color: 0xffd166 })
    );
    mesh.position.copy(shooter.sprite.position);
    this.scene.add(mesh);

    const target = this.boss.position.clone();
    this.shots.push({
      mesh,
      from: shooter.sprite.position.clone(),
      to: target,
      t: 0,
      damage,
      color: shooter.sprite.material.color.clone(),
    });
  }

  _hitBoss(damage, color) {
    this.hp = Math.max(0, this.hp - damage);
    this.flash = 1;
    this._floater(`-${damage}`, this.boss.position, color);

    if (this.hp === 0) this._levelCleared();
  }

  _floater(text, origin, color) {
    const sprite = makeLabelSprite(text, {
      background: null,
      border: null,
      color: `#${color.getHexString()}`,
      padding: 0,
      worldHeight: 0.9,
      font: '800 56px system-ui, -apple-system, "Segoe UI", sans-serif',
    });
    sprite.material.depthWrite = false;
    scaleLabel(sprite, 1);
    sprite.position.copy(origin).add(new THREE.Vector3((Math.random() - 0.5) * 2, 1.6, 0.4));
    this.scene.add(sprite);
    this.floaters.push({ sprite, born: performance.now(), life: 900 });
  }

  _explode(origin, color = 0x7b2bff, count = 18) {
    for (let i = 0; i < count; i++) {
      const mesh = new THREE.Mesh(
        new THREE.SphereGeometry(0.1 + Math.random() * 0.12, 6, 6),
        new THREE.MeshBasicMaterial({ color, transparent: true })
      );
      mesh.position.copy(origin);
      const velocity = new THREE.Vector3(
        (Math.random() - 0.5) * 9,
        Math.random() * 7,
        (Math.random() - 0.5) * 9
      );
      this.scene.add(mesh);
      this.sparks.push({ mesh, velocity, life: 0.9 });
    }
  }

  _levelCleared() {
    this._explode(this.boss.position, 0xffca3a, 26);
    const now = performance.now();

    if (this.level >= MAX_LEVEL) {
      this.state = "victory";
      this.banner = "¡JEFE FINAL DERROTADO!";
      this.bannerUntil = now + WIN_BANNER_MS;
      return;
    }

    this.level += 1;
    this.maxHp = hpFor(this.level);
    this.hp = this.maxHp;
    this.boss.scale.setScalar(1 + (this.level - 1) * 0.1);
    this.banner = `¡NIVEL ${this.level - 1} SUPERADO! · EL JEFE SE ENFURECE`;
    this.bannerUntil = now + LEVEL_BANNER_MS;
  }

  _resetBattle() {
    this.level = 1;
    this.maxHp = hpFor(1);
    this.hp = this.maxHp;
    this.state = "fight";
    this.banner = "";
    this.boss.scale.setScalar(1);
  }

  update(dt) {
    this.time += dt;
    const now = performance.now();

    if (this.state === "victory" && now > this.bannerUntil) this._resetBattle();

    // Boss idle motion and hit flash.
    const { core, ring } = this.boss.userData;
    core.rotation.y += dt * 0.7;
    core.rotation.x += dt * 0.25;
    ring.rotation.z += dt * 0.9;
    this.boss.position.y = this.bossOrigin.y + Math.sin(this.time * 1.6) * 0.25;
    this.flash = Math.max(0, this.flash - dt * 5);
    core.material.emissiveIntensity = 1 + this.flash * 3;

    for (const participant of this.participants.values()) {
      this._placeParticipant(participant);
      const grow = easeOut((now - participant.born) / 400);
      participant.sprite.scale.set(1.5 * grow, 1.5 * grow, 1);
      scaleLabel(participant.label, grow);
    }

    // Shots travel to the boss, then deal damage.
    const flying = [];
    for (const shot of this.shots) {
      shot.t = Math.min(1, shot.t + dt * SHOT_SPEED);
      shot.mesh.position.lerpVectors(shot.from, shot.to, shot.t);
      if (shot.t >= 1) {
        this.scene.remove(shot.mesh);
        shot.mesh.geometry.dispose();
        shot.mesh.material.dispose();
        this._hitBoss(shot.damage, shot.color);
        this._explode(shot.to, 0xffd166, 6);
      } else {
        flying.push(shot);
      }
    }
    this.shots = flying;

    const aliveFloaters = [];
    for (const floater of this.floaters) {
      const t = (now - floater.born) / floater.life;
      if (t >= 1) {
        disposeSprite(this.scene, floater.sprite);
        continue;
      }
      floater.sprite.position.y += dt * 1.4;
      floater.sprite.material.opacity = 1 - t;
      aliveFloaters.push(floater);
    }
    this.floaters = aliveFloaters;

    const aliveSparks = [];
    for (const spark of this.sparks) {
      spark.life -= dt;
      if (spark.life <= 0) {
        this.scene.remove(spark.mesh);
        spark.mesh.geometry.dispose();
        spark.mesh.material.dispose();
        continue;
      }
      spark.velocity.y -= 12 * dt;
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
    hud.text("BATALLA DEL JEFE", center, 24, { size: 13, align: "center", color: "#c9b6ff", weight: 800 });
    hud.text(`Nivel ${this.level} / ${MAX_LEVEL}`, center, 42, {
      size: 11,
      align: "center",
      color: "#8f97b8",
    });

    const barWidth = Math.min(w * 0.82, 520);
    const barX = center - barWidth / 2;
    hud.bar(barX, 56, barWidth, 14, this.hp / this.maxHp, { fill: "#ff4f6d" });
    hud.text(`${this.hp} / ${this.maxHp}`, center, 63, {
      size: 10,
      align: "center",
      color: "#ffe3e8",
      weight: 700,
    });

    // Kept above the connection pill that sits in the bottom-left corner.
    hud.text("Enviá regalos para atacar", 16, h - 64, { size: 11, color: "#c9b6ff" });
    hud.text(
      `${this.participants.size} participante${this.participants.size === 1 ? "" : "s"}`,
      16,
      h - 46,
      { size: 11, color: "#8f97b8" }
    );

    if (!this.participants.size) {
      hud.text("Esperando participantes…", center, h * 0.62, {
        size: 12,
        align: "center",
        color: "#8f97b8",
      });
    }

    if (!this.banner) return;
    if (performance.now() >= this.bannerUntil) {
      this.banner = "";
      return;
    }
    const victory = this.state === "victory";
    hud.text(this.banner, center, h * 0.2, {
      size: victory ? 20 : 14,
      align: "center",
      color: victory ? "#ffd166" : "#c9b6ff",
      weight: 800,
    });
  }

  onResize(w, h) {
    this.portrait = h > w * 1.05;
    this.hud.resize(w, h);
    for (const participant of this.participants.values()) this._placeParticipant(participant);
  }

  dispose() {
    this.hud.dispose();
    for (const participant of this.participants.values()) {
      disposeSprite(this.scene, participant.sprite);
      disposeSprite(this.scene, participant.label);
    }
    for (const shot of this.shots) this.scene.remove(shot.mesh);
    for (const floater of this.floaters) disposeSprite(this.scene, floater.sprite);
    for (const spark of this.sparks) this.scene.remove(spark.mesh);
    this.participants.clear();
    this.shots = [];
    this.floaters = [];
    this.sparks = [];
  }
}
