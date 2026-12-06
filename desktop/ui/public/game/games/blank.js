import * as THREE from "three";
import { GameBase } from "./GameBase.js";

// Minimal template: copy this file to create a new game.
export class BlankGame extends GameBase {
  init() {
    this.scene.add(new THREE.AmbientLight(0xffffff, 1));
  }
  onEvent(event) { console.log("event", event); }
  onAction(action) { console.log("action", action); }
}
