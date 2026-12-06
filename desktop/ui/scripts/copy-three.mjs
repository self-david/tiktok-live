// Copia three.js a la ventana de stream y al frontend del navegador para que
// ninguno dependa de unpkg: ambos cargan sin internet.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const uiRoot = join(dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = join(uiRoot, "..", "..");
const source = join(uiRoot, "node_modules", "three", "build", "three.module.js");

const targets = [
  join(uiRoot, "public", "game", "vendor"),
  join(repoRoot, "frontend", "static", "vendor"),
];

for (const dir of targets) {
  mkdirSync(dir, { recursive: true });
  copyFileSync(source, join(dir, "three.module.js"));
  console.log(`three.module.js → ${dir}`);
}
