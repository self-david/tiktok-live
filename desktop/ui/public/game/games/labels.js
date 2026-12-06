import * as THREE from "three";

// Shared helpers for the name tags and effects drawn by the games.

export const easeOut = (t) => 1 - Math.pow(1 - Math.min(1, Math.max(0, t)), 3);

const DEFAULT_FONT = '600 40px system-ui, -apple-system, "Segoe UI", sans-serif';

// A pill-shaped label on its own canvas, so it always faces the camera.
export function makeLabelSprite(text, options = {}) {
  const {
    font = DEFAULT_FONT,
    height = 64,
    padding = 48,
    worldHeight = 0.72,
    background = "rgba(6, 11, 24, 0.72)",
    border = "rgba(150, 200, 255, 0.28)",
    color = "#ffffff",
  } = options;

  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const measure = document.createElement("canvas").getContext("2d");
  measure.font = font;
  const width = Math.ceil(measure.measureText(text).width) + padding;

  const canvas = document.createElement("canvas");
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  const g = canvas.getContext("2d");
  g.scale(dpr, dpr);
  g.font = font;
  g.textAlign = "center";
  g.textBaseline = "middle";

  if (background) {
    g.beginPath();
    g.roundRect(0, 0, width, height, height / 2);
    g.fillStyle = background;
    g.fill();
    g.lineWidth = 2;
    g.strokeStyle = border;
    g.stroke();
  }

  g.fillStyle = color;
  g.fillText(text, width / 2, height / 2 + 1);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  const sprite = new THREE.Sprite(
    new THREE.SpriteMaterial({ map: texture, transparent: true, depthWrite: false })
  );
  sprite.userData.aspect = width / height;
  sprite.userData.worldHeight = worldHeight;
  sprite.scale.set(0, 0, 1);
  return sprite;
}

export function scaleLabel(sprite, k) {
  const { aspect, worldHeight } = sprite.userData;
  sprite.scale.set(worldHeight * aspect * k, worldHeight * k, 1);
}

export function disposeSprite(scene, sprite) {
  scene.remove(sprite);
  sprite.material.map?.dispose();
  sprite.material.dispose();
}
