// Sincroniza los assets compartidos de la ventana de stream.
// Fuente única: frontend/games (juegos) y node_modules/three.
import { copyFileSync, mkdirSync, readdirSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const uiRoot = join(dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = join(uiRoot, "..", "..");

// Juegos: frontend/games es la única fuente de verdad.
const gamesSource = join(repoRoot, "frontend", "games");
const gamesTarget = join(uiRoot, "public", "game", "games");
rmSync(gamesTarget, { recursive: true, force: true });
mkdirSync(gamesTarget, { recursive: true });
for (const file of readdirSync(gamesSource)) {
  if (file.endsWith(".js")) {
    copyFileSync(join(gamesSource, file), join(gamesTarget, file));
  }
}
console.log(`games → ${gamesTarget}`);

// three.js para el overlay y para el modo navegador (sin CDN).
const three = join(uiRoot, "node_modules", "three", "build", "three.module.js");
// El overlay importa three con una ruta relativa (sin importmap inline, que
// quedaría bloqueado por el CSP de la app): por eso copia junto a main.js.
for (const dir of [
  join(uiRoot, "public", "game", "vendor"),
  join(uiRoot, "public", "game", "static", "vendor"),
  join(repoRoot, "frontend", "static", "vendor"),
]) {
  mkdirSync(dir, { recursive: true });
  copyFileSync(three, join(dir, "three.module.js"));
  console.log(`three.module.js → ${dir}`);
}
