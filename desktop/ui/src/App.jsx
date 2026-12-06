import React, { useEffect, useState, useRef } from "react";
import { WebviewWindow } from "@tauri-apps/api/webviewWindow";
import "./App.css";

const SIDECAR = "http://127.0.0.1:8799";

export default function App() {
  const [status, setStatus] = useState("iniciando…");
  const [clients, setClients] = useState(0);
  const [gifts, setGifts] = useState({});
  const [ttUser, setTtUser] = useState("");
  const [ttStatus, setTtStatus] = useState("TikTok: desconectado");
  const [signKey, setSignKey] = useState(() => localStorage.getItem("signKey") || "");
  const [logFilter, setLogFilter] = useState("all");
  const [logEntries, setLogEntries] = useState([]);
  const [game, setGame] = useState("circles");
  const wsRef = useRef(null);

  const appendLog = (kind, text) => setLogEntries((prev) => {
    const next = [...prev, { kind, text, ts: Date.now() }];
    return next.slice(-500);
  });

  useEffect(() => {
    let ws;
    const connect = () => {
      ws = new WebSocket("ws://127.0.0.1:8799/ws");
      ws.onopen = () => setStatus("WS conectado");
      ws.onclose = () => { setStatus("WS desconectado"); setTimeout(connect, 1500); };
      ws.onmessage = (ev) => {
        try {
          const m = JSON.parse(ev.data);
          if (m.type === "event") {
            const kind = m.event?.kind || "event";
            const nick = m.event?.user?.nickname || "?";
            const extra = kind === "comment" ? `: ${m.event?.data?.text || ""}` : kind === "gift" ? ` ${m.event?.data?.gift || ""} x${m.event?.data?.count || 1}` : kind === "like" ? ` x${m.event?.data?.count || 1}` : "";
            appendLog(kind, `[${kind}] ${nick}${extra}`);
          } else if (m.type === "action") {
            appendLog("action", `[action] ${m.action?.name} · ${m.action?.user?.nickname || "?"}`);
          }
        } catch {}
      };
      wsRef.current = ws;
    };
    connect();
    return () => ws && ws.close();
  }, []);

  useEffect(() => {
    fetch(`${SIDECAR}/api/config`).then((r) => r.json()).then((j) => {
      setGifts(j.gifts || {});
      setClients(j.clients || 0);
    }).catch(() => {});
    const id = setInterval(() => {
      fetch(`${SIDECAR}/api/config`).then((r) => r.json()).then((j) => setClients(j.clients || 0)).catch(() => {});
    }, 3000);
    return () => clearInterval(id);
  }, []);

  const saveGifts = async () => {
    const r = await fetch(`${SIDECAR}/api/config`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ gifts }),
    });
    const j = await r.json();
    if (j.gifts) setGifts(j.gifts);
    appendLog("system", "[config] guardado");
  };

  const updateGift = (k, v) => setGifts((g) => ({ ...g, [k]: v }));
  const addGift = () => setGifts((g) => ({ ...g, "": "" }));
  const removeGift = (k) => setGifts((g) => { const c = { ...g }; delete c[k]; return c; });

  const renameGift = (oldKey, newKey) => {
    if (oldKey === newKey) return;
    setGifts((g) => {
      const c = { ...g };
      const v = c[oldKey];
      delete c[oldKey];
      c[newKey] = v;
      return c;
    });
  };

  const startDemo = () => fetch(`${SIDECAR}/api/demo/start`, { method: "POST" });
  const stopDemo = () => fetch(`${SIDECAR}/api/demo/stop`, { method: "POST" });

  const startTikTok = async () => {
    if (!ttUser.trim()) { setTtStatus("TikTok: falta usuario"); return; }
    setTtStatus("TikTok: conectando…");
    setLogEntries([]);
    localStorage.setItem("signKey", signKey);
    const r = await fetch(`${SIDECAR}/api/tiktok/start`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user: ttUser.trim(), sign_api_key: signKey.trim() || undefined }),
    });
    const j = await r.json();
    if (!j.ok) setTtStatus(`TikTok: error ${j.error || ""}`);
  };
  const stopTikTok = async () => {
    await fetch(`${SIDECAR}/api/tiktok/stop`, { method: "POST" });
    setTtStatus("TikTok: desconectado");
  };

  useEffect(() => {
    const id = setInterval(async () => {
      try {
        const r = await fetch(`${SIDECAR}/api/tiktok/status`);
        const j = await r.json();
        if (j.connected) setTtStatus(`TikTok: conectado a ${ttUser || ""}`.trim());
        else if (j.error) setTtStatus(`TikTok: ${j.error}`);
        else if (j.running) setTtStatus("TikTok: conectando…");
        else setTtStatus("TikTok: desconectado");
      } catch {}
    }, 4000);
    return () => clearInterval(id);
  }, []);

  const launchGame = async () => {
    const label = "game-" + Date.now();
    const url = `${window.location.origin}/game/index.html?game=${encodeURIComponent(game)}`;
    const win = new WebviewWindow(label, {
      url,
      title: `Juego: ${game}`,
      width: 960,
      height: 600,
      decorations: false,
      resizable: false,
      center: true,
      shadow: false,
    });
    win.once("tauri://created", () => appendLog("system", `[game] ventana creada: ${game}`));
    win.once("tauri://error", (e) => appendLog("system", `[game] error: ${e}`));
  };

  return (
    <div className="app">
      <h1>Panel principal</h1>
      <div className="subtitle">Estado: {status} · Clientes: {clients}</div>

      <section className="card">
        <h2>Demo / TikTok</h2>
        <div className="row">
          <button className="btn" onClick={startDemo}>Iniciar demo</button>
          <button className="btn danger" onClick={stopDemo}>Detener demo</button>
        </div>
        <div className="row">
          <input className="input" value={ttUser} onChange={(e) => setTtUser(e.target.value)} placeholder="@usuario TikTok" />
          <button className="btn" onClick={startTikTok}>Conectar TikTok</button>
          <button className="btn danger" onClick={stopTikTok}>Desconectar</button>
        </div>
        <div className="row" style={{ marginTop: 6 }}>
          <input className="input" type="password" value={signKey} onChange={(e) => setSignKey(e.target.value)} placeholder="API key EulerStream (opcional, para evitar rate limit)" />
        </div>
        <div className="muted">{ttStatus}</div>
      </section>

      <section className="card">
        <h2>Mapeo regalo → acción</h2>
        <table className="table">
          <tbody>
            {Object.entries(gifts).map(([g, a]) => (
              <tr key={g}>
                <td><input value={g} onChange={(e) => renameGift(g, e.target.value)} /></td>
                <td><input value={a} onChange={(e) => updateGift(g, e.target.value)} /></td>
                <td><button className="btn danger" onClick={() => removeGift(g)}>✕</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn" onClick={addGift}>Añadir fila</button>
          <button className="btn" onClick={saveGifts}>Guardar</button>
        </div>
      </section>

      <section className="card">
        <h2>Lanzar juego (ventana nueva)</h2>
        <div className="row">
          <select className="select" value={game} onChange={(e) => setGame(e.target.value)}>
            <option value="robotArena">robotArena</option>
            <option value="circles">circles</option>
            <option value="blank">blank</option>
          </select>
          <button className="btn" onClick={launchGame}>Levantar juego</button>
        </div>
        <div className="muted">La ventana de juego es borderless y es la que se captura en OBS.</div>
      </section>

      <section className="card">
        <h2>Log</h2>
        <div className="row" style={{ marginBottom: 6 }}>
          <select className="select" value={logFilter} onChange={(e) => setLogFilter(e.target.value)}>
            <option value="all">Todos</option>
            <option value="join">Se unieron</option>
            <option value="comment">Comentarios</option>
            <option value="like">Likes</option>
            <option value="follow">Follows</option>
            <option value="gift">Regalos</option>
            <option value="action">Acciones</option>
            <option value="system">Sistema</option>
          </select>
          <button className="btn" onClick={() => setLogEntries([])}>Limpiar</button>
        </div>
        <pre className="log">{logEntries.filter(e => logFilter === "all" || e.kind === logFilter).map(e => e.text).join("\n")}</pre>
      </section>
    </div>
  );
}
