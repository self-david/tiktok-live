const statusEl = document.getElementById("status");
const clientsEl = document.getElementById("clients");
const tableBody = document.querySelector("#giftTable tbody");
const logEl = document.getElementById("log");
const msgEl = document.getElementById("msg");

function addRow(gift = "", action = "") {
  const tr = document.createElement("tr");
  tr.innerHTML = `
    <td><input class="g" value="${escape(gift)}" placeholder="Rose" /></td>
    <td><input class="a" value="${escape(action)}" placeholder="burst" /></td>
    <td><button class="admin__del" type="button">✕</button></td>`;
  tr.querySelector(".admin__del").onclick = () => tr.remove();
  tableBody.appendChild(tr);
}

function escape(v) {
  return String(v ?? "").replace(/"/g, "&quot;");
}

function collectMap() {
  const out = {};
  for (const tr of tableBody.querySelectorAll("tr")) {
    const g = tr.querySelector(".g").value.trim();
    const a = tr.querySelector(".a").value.trim();
    if (g) out[g] = a;
  }
  return out;
}

async function loadConfig() {
  const r = await fetch("/api/config");
  const j = await r.json();
  tableBody.innerHTML = "";
  for (const [g, a] of Object.entries(j.gifts || {})) addRow(g, a);
  clientsEl.textContent = j.clients ?? 0;
}

function logLine(text) {
  logEl.textContent = (logEl.textContent + text + "\n").slice(-4000);
  logEl.scrollTop = logEl.scrollHeight;
}

// WebSocket
let ws;
function connect() {
  const url = (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws";
  ws = new WebSocket(url);
  ws.onopen = () => { statusEl.textContent = "conectado"; };
  ws.onclose = () => { statusEl.textContent = "desconectado"; setTimeout(connect, 1500); };
  ws.onmessage = (ev) => {
    let msg; try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.type === "hello") {
      // ok
    } else if (msg.type === "event") {
      const e = msg.event || {};
      logLine(`[event] ${e.kind} · ${e.user?.nickname || "?"}`);
      clientsEl.textContent = clientsEl.textContent; // keep
    } else if (msg.type === "action") {
      const a = msg.action || {};
      logLine(`[action] ${a.name} · ${a.user?.nickname || "?"}`);
    }
  };
}
connect();

// Poll clients
setInterval(async () => {
  try {
    const r = await fetch("/api/config");
    const j = await r.json();
    clientsEl.textContent = j.clients;
  } catch {}
}, 3000);

document.getElementById("addRow").onclick = () => addRow();
document.getElementById("saveMap").onclick = async () => {
  msgEl.textContent = "Guardando…";
  try {
    const r = await fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ gifts: collectMap() }),
    });
    const j = await r.json();
    msgEl.textContent = r.ok ? "Guardado ✔" : "Error";
    if (j.gifts) {
      tableBody.innerHTML = "";
      for (const [g, a] of Object.entries(j.gifts)) addRow(g, a);
    }
  } catch (e) {
    msgEl.textContent = "Error: " + e.message;
  }
};
document.getElementById("demoStart").onclick = () => fetch("/api/demo/start", { method: "POST" });
document.getElementById("demoStop").onclick = () => fetch("/api/demo/stop", { method: "POST" });

loadConfig();
