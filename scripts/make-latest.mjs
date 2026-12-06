import { readFileSync, writeFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const root = process.cwd();
const conf = JSON.parse(
  readFileSync(join(root, "desktop/src-tauri/tauri.conf.json"), "utf8")
);
const version = process.env.VERSION || conf.version;
const tag = process.env.TAG || `v${version}`;
const repo = process.env.GITHUB_REPOSITORY || "self-david/tiktok-live";
const notes = process.env.NOTES || `TikTok LIVE ${tag}`;
const dir = join(root, "desktop/src-tauri/target/release/bundle/nsis");

const files = readdirSync(dir);
const exe = files.find(
  (file) => file.endsWith("-setup.exe") && files.includes(`${file}.sig`)
);
if (!exe) {
  throw new Error(`No hay instalador NSIS en ${dir}: ${files.join(", ")}`);
}

const signature = readFileSync(join(dir, `${exe}.sig`), "utf8").trim();
if (!signature) {
  throw new Error(`La firma de ${exe} está vacía`);
}

const manifest = {
  version,
  notes,
  pub_date: new Date().toISOString(),
  platforms: {
    "windows-x86_64": {
      signature,
      url: `https://github.com/${repo}/releases/download/${tag}/${encodeURIComponent(exe)}`,
    },
  },
};

writeFileSync(join(root, "latest.json"), JSON.stringify(manifest, null, 2));
console.log(`latest.json -> ${exe}`);
