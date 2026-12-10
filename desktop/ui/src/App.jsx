import React, { useEffect, useRef, useState } from "react";
import { WebviewWindow } from "@tauri-apps/api/webviewWindow";
import { invoke } from "@tauri-apps/api/core";
import Creator from "./Creator";
import Roblox from "./Roblox";
import Assets from "./Assets";
import Settings from "./Settings";
import "./App.css";

const DEFAULT_PORT = 8799;
// En el navegador (npm run dev) se puede apuntar a otro motor: ?enginePort=8811.
const portFromUrl = () => {
  const value = Number(new URLSearchParams(window.location.search).get("enginePort"));
  return Number.isFinite(value) && value > 0 ? value : DEFAULT_PORT;
};

const DEFAULT_SETTINGS = {
  tiktok: { user: "", sign_api_key: "" },
  overlay: { game: "robotArena" },
  audio: { master: 0.8, muted: false },
  sounds: {
    join: { sound: "pop", volume: 0.6 },
    comment: { sound: "none", volume: 0.6 },
    gift: { sound: "none", volume: 0.8 },
    like: { sound: "none", volume: 0.5 },
    follow: { sound: "chime", volume: 0.7 },
    action: { sound: "coin", volume: 0.9 },
  },
  animations: { enabled: true, style: "confetti", duration: 1.8, intensity: 0.8 },
  ai: {
    enabled: false,
    base_url: "http://127.0.0.1:11434",
    model: "nemotron-3.5-bolt:e4b",
    system_prompt:
      "Sos el co-host conversacional de un LIVE de TikTok. Respondé en español rioplatense, en 1 o 2 frases cortas, con humor y sin markdown. Leé el comentario o evento y contestá como si estuvieras en el stream. No inventes datos personales ni prometas cosas que no podés cumplir.",
    temperature: 0.7,
    max_tokens: 120,
    cooldown: 5,
    timeout: 60,
    respond_to: ["comment", "join", "gift"],
  },
  tts: {
    enabled: false,
    engine: "kokoro",
    voice: "ef_dora",
    speed: 1,
    volume: 0.9,
    lang: "es",
  },
};

const GAMES = [
  { id: "robotArena", label: "Robot Arena" },
  { id: "circles", label: "Círculos" },
  { id: "bossBattle", label: "Batalla del jefe" },
  { id: "race", label: "Carrera a la meta" },
  { id: "cooking", label: "Cocina LIVE" },
  { id: "blank", label: "Lienzo vacío" },
];

const KIND_LABEL = {
  join: "Entrada",
  gift: "Regalo",
  comment: "Comentario",
  like: "Like",
  follow: "Follow",
  share: "Compartido",
  action: "Acción",
  ai: "IA",
  system: "Sistema",
};

const STATUS_VIEW = {
  idle: { tone: "muted", text: "Sin conexión" },
  connecting: { tone: "pending", text: "Conectando con TikTok…" },
  connected: { tone: "ok", text: "Conectado" },
  offline: { tone: "warn", text: "Usuario fuera de línea" },
  ended: { tone: "muted", text: "La transmisión terminó" },
  error: { tone: "bad", text: "Error de conexión" },
  demo: { tone: "ok", text: "Modo demo activo · eventos simulados" },
};

const EMPTY_COUNTS = { join: 0, gift: 0, comment: 0, like: 0, follow: 0 };

function clockTime(ts) {
  return new Date(ts).toLocaleTimeString("es-AR", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function eventText(event) {
  const nick = event?.user?.nickname || event?.user?.id || "?";
  const data = event?.data || {};
  switch (event?.kind) {
    case "comment":
      return `${nick}: ${data.text || ""}`;
    case "gift":
      return `${nick} envió ${data.gift || "un regalo"}${data.count > 1 ? ` x${data.count}` : ""}`;
    case "like":
      return `${nick} dejó ${data.count || 1} likes`;
    case "follow":
      return `${nick} empezó a seguirte`;
    case "share":
      return `${nick} compartió el LIVE`;
    case "join":
      return `${nick} entró al LIVE`;
    default:
      return nick;
  }
}

export default function App() {
  const [engine, setEngine] = useState("checking"); // checking | ok | down
  const [wsState, setWsState] = useState("connecting"); // connecting | open | closed
  const [status, setStatus] = useState(null);
  const [user, setUser] = useState("");
  const [signKey, setSignKey] = useState("");
  const [view, setView] = useState("panel");
  const [settings, setSettings] = useState(DEFAULT_SETTINGS);
  const [settingsMsg, setSettingsMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);
  const [rows, setRows] = useState([]);
  const [saveMsg, setSaveMsg] = useState("");
  const [feed, setFeed] = useState([]);
  const [filter, setFilter] = useState("all");
  const [counts, setCounts] = useState(EMPTY_COUNTS);
  const [enginePort, setEnginePort] = useState(portFromUrl);
  const [engineHealth, setEngineHealth] = useState(null);
  const [updateInfo, setUpdateInfo] = useState(null);
  const [updateState, setUpdateState] = useState("idle"); // idle | checking | available | downloading | error
  const [updateProgress, setUpdateProgress] = useState(0);
  const [updateError, setUpdateError] = useState("");
  const pendingUpdate = useRef(null);

  // La key de firma vive solo en el motor: no se guarda en el navegador.
  useEffect(() => {
    localStorage.removeItem("signKey");
  }, []);

  // Resolve the real engine port exposed by Tauri (falls back to 8799 in browser dev).
  useEffect(() => {
    if (!window.__TAURI__?.core?.invoke) return;
    invoke("engine_port")
      .then((port) => {
        if (typeof port === "number" && port > 0) setEnginePort(port);
      })
      .catch(() => {});
  }, []);
  const [game, setGame] = useState("robotArena");
  const nextRowId = useRef(1);

  // Signed auto-updates (tauri-plugin-updater). Only in the desktop app.
  const checkUpdates = async (manual = false) => {
    if (!window.__TAURI__) {
      if (manual) {
        setNotice({ tone: "bad", text: "Las actualizaciones solo están disponibles en la app de escritorio." });
      }
      return;
    }
    setUpdateState("checking");
    setUpdateError("");
    try {
      const { check } = await import("@tauri-apps/plugin-updater");
      const update = await check();
      if (!update) {
        pendingUpdate.current = null;
        setUpdateInfo(null);
        setUpdateState("idle");
        if (manual) setNotice({ tone: "ok", text: "Ya tenés la última versión." });
        return;
      }
      pendingUpdate.current = update;
      setUpdateInfo({ version: update.version, notes: update.body || "" });
      setUpdateState("available");
    } catch {
      setUpdateState("idle");
      if (manual) setNotice({ tone: "bad", text: "No se pudo buscar actualizaciones." });
    }
  };

  const installUpdate = async () => {
    const update = pendingUpdate.current;
    if (!update) return;
    setUpdateState("downloading");
    setUpdateProgress(0);
    setUpdateError("");
    try {
      let total = 0;
      let received = 0;
      await update.downloadAndInstall((event) => {
        if (event.event === "Started") {
          total = event.data?.contentLength || 0;
        } else if (event.event === "Progress") {
          received += event.data?.chunkLength || 0;
          if (total > 0) setUpdateProgress(Math.min(99, Math.round((received / total) * 100)));
        } else if (event.event === "Finished") {
          setUpdateProgress(100);
        }
      });
      const { relaunch } = await import("@tauri-apps/plugin-process");
      await relaunch();
    } catch {
      setUpdateState("error");
      setUpdateError("No se pudo instalar la actualización. Reintentá en un momento.");
    }
  };

  useEffect(() => {
    if (!window.__TAURI__) return undefined;
    const first = setTimeout(() => checkUpdates(false), 4000);
    const interval = setInterval(() => checkUpdates(false), 6 * 60 * 60 * 1000);
    return () => {
      clearTimeout(first);
      clearInterval(interval);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const SIDECAR = `http://127.0.0.1:${enginePort}`;

  const state = status?.state || "idle";
  const running = Boolean(status?.running);
  const statusView = STATUS_VIEW[state] || STATUS_VIEW.idle;
  const isDemo = Boolean(status?.demo);

  const pushFeed = (kind, text) => {
    setFeed((prev) => {
      const next = [
        ...prev,
        {
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          kind,
          text,
          ts: Date.now(),
        },
      ];
      return next.length > 300 ? next.slice(next.length - 300) : next;
    });
  };

  const resetFeed = () => {
    setFeed([]);
    setCounts(EMPTY_COUNTS);
  };

  // Poll the engine for connection state.
  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const response = await fetch(`${SIDECAR}/api/tiktok/status`, { cache: "no-store" });
        const data = await response.json();
        if (!alive) return;
        setStatus(data);
        setEngine("ok");
      } catch {
        if (alive) setEngine("down");
      }
    };
    tick();
    const id = setInterval(tick, 1500);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [enginePort]);

  // If the engine is down, ask the shell whether its files are complete.
  useEffect(() => {
    if (engine === "ok") {
      setEngineHealth(null);
      return undefined;
    }
    if (engine !== "down" || !window.__TAURI__?.core?.invoke) return undefined;
    let alive = true;
    invoke("engine_health")
      .then((health) => {
        if (alive) setEngineHealth(health);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [engine]);

  const repairEngine = async () => {
    try {
      await invoke("open_engine_download");
    } catch {
      window.open("https://github.com/self-david/tiktok-live/releases/latest", "_blank");
    }
  };

  const restartEngine = async () => {
    try {
      const port = await invoke("restart_engine");
      if (typeof port === "number" && port > 0) setEnginePort(port);
    } catch (error) {
      setNotice({ tone: "bad", text: String(error) });
    }
  };

  // Initial gift map. Retries while the engine is still starting.
  useEffect(() => {
    let alive = true;
    let timer = null;
    const load = () => {
      fetch(`${SIDECAR}/api/config`, { cache: "no-store" })
        .then((response) => response.json())
        .then((data) => {
          if (!alive) return;
          setEngine("ok");
          setRows(
            Object.entries(data.gifts || {}).map(([gift, action]) => ({
              id: nextRowId.current++,
              gift,
              action,
            }))
          );
        })
        .catch(() => {
          if (alive) timer = setTimeout(load, 2000);
        });
    };
    load();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [enginePort]);

  // User settings (Euler key, overlay, sounds, audio).
  useEffect(() => {
    let alive = true;
    let timer = null;
    const load = () => {
      fetch(`${SIDECAR}/api/settings`, { cache: "no-store" })
        .then((response) => response.json())
        .then((data) => {
          if (!alive) return;
          const next = data.settings || DEFAULT_SETTINGS;
          setSettings(next);
          if (next.tiktok?.user) setUser(next.tiktok.user);
          if (next.overlay?.game) setGame(next.overlay.game);
        })
        .catch(() => {
          if (alive) timer = setTimeout(load, 2000);
        });
    };
    load();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [enginePort]);

  // Live event feed.
  useEffect(() => {
    let socket = null;
    let retry = null;
    let stopped = false;

    const connect = () => {
      try {
        socket = new WebSocket(`ws://127.0.0.1:${enginePort}/ws`);
      } catch {
        retry = setTimeout(connect, 2000);
        return;
      }
      socket.onopen = () => setWsState("open");
      socket.onclose = () => {
        if (stopped) return;
        setWsState("closed");
        retry = setTimeout(connect, 2000);
      };
      socket.onerror = () => socket && socket.close();
      socket.onmessage = (message) => {
        let payload;
        try {
          payload = JSON.parse(message.data);
        } catch {
          return;
        }
        if (payload.type === "event") {
          const event = payload.event || {};
          const kind = event.kind || "system";
          pushFeed(kind, eventText(event));
          setCounts((prev) =>
            kind in prev ? { ...prev, [kind]: prev[kind] + 1 } : prev
          );
        } else if (payload.type === "action") {
          const action = payload.action || {};
          pushFeed(
            "action",
            `${action.name || "acción"} · ${action.user?.nickname || "?"}`
          );
        } else if (payload.type === "ai") {
          const response = payload.ai || {};
          if (response.text) pushFeed("ai", response.text);
        }
      };
    };

    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      if (socket) socket.close();
    };
  }, [enginePort]);

  const request = async (path, body) => {
    const response = await fetch(`${SIDECAR}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    return response.json();
  };

  const connectLive = async () => {
    const clean = user.trim().replace(/^@+/, "");
    if (!clean) {
      setNotice({ tone: "bad", text: "Escribí el usuario de TikTok que está en vivo." });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const data = await request("/api/tiktok/start", {
        user: clean,
        sign_api_key: signKey.trim() || undefined,
      });
      if (!data.ok) {
        setNotice({ tone: "bad", text: data.error || "No se pudo iniciar la conexión." });
      } else {
        resetFeed();
      }
    } catch {
      setEngine("down");
      setNotice({ tone: "bad", text: "El motor local no responde." });
    } finally {
      setBusy(false);
    }
  };

  const disconnectLive = async () => {
    setBusy(true);
    setNotice(null);
    try {
      await request("/api/tiktok/stop");
    } catch {
      setEngine("down");
    } finally {
      setBusy(false);
    }
  };

  const toggleDemo = async () => {
    setBusy(true);
    setNotice(null);
    try {
      await request(isDemo ? "/api/demo/stop" : "/api/demo/start");
      resetFeed();
    } catch {
      setEngine("down");
    } finally {
      setBusy(false);
    }
  };

  const editRow = (id, field, value) =>
    setRows((prev) => prev.map((row) => (row.id === id ? { ...row, [field]: value } : row)));

  const addRow = () =>
    setRows((prev) => [...prev, { id: nextRowId.current++, gift: "", action: "" }]);

  const removeRow = (id) => setRows((prev) => prev.filter((row) => row.id !== id));

  const saveGifts = async () => {
    const gifts = {};
    for (const row of rows) {
      const gift = row.gift.trim();
      if (gift) gifts[gift] = row.action.trim();
    }
    setSaveMsg("Guardando…");
    try {
      const data = await request("/api/config", { gifts });
      if (data.ok) {
        setRows(
          Object.entries(data.gifts || {}).map(([gift, action]) => ({
            id: nextRowId.current++,
            gift,
            action,
          }))
        );
        setSaveMsg("Guardado ✓");
        setTimeout(() => setSaveMsg(""), 2500);
      } else {
        setSaveMsg("No se pudo guardar");
      }
    } catch {
      setSaveMsg("No se pudo guardar");
    }
  };

  const saveSettings = async (options = {}) => {
    setSettingsMsg("Guardando…");
    const clearKey = Boolean(options?.clearSignKey);
    const typedKey = signKey.trim();
    const tiktok = {
      ...settings.tiktok,
      user: user.trim().replace(/^@+/, ""),
    };
    if (typedKey) tiktok.sign_api_key = typedKey;
    if (clearKey) {
      tiktok.sign_api_key = "";
      tiktok.clear_sign_api_key = true;
    }
    const next = {
      ...settings,
      tiktok,
      overlay: { ...settings.overlay, game },
    };
    try {
      const data = await request("/api/settings", { settings: next });
      if (data.ok) {
        setSettings(data.settings);
        setSignKey("");
        setSettingsMsg(clearKey ? "API key borrada ✓" : "Guardado ✓");
        setTimeout(() => setSettingsMsg(""), 2500);
      } else {
        setSettingsMsg("No se pudo guardar");
      }
    } catch {
      setSettingsMsg("No se pudo guardar");
    }
  };

  const launchStream = async () => {
    const label = `stream-${game}`;
    const url = `${window.location.origin}/game/index.html?game=${encodeURIComponent(game)}&port=${enginePort}`;
    try {
      if (window.__TAURI__) {
        const existing = await WebviewWindow.getByLabel(label);
        if (existing) {
          await existing.setFocus();
          return;
        }
        new WebviewWindow(label, {
          url,
          title: `Stream · ${game}`,
          width: 450,
          height: 800,
          minWidth: 360,
          minHeight: 640,
          decorations: false,
          resizable: true,
          center: true,
        });
        return;
      }
    } catch (error) {
      console.warn("No se pudo abrir la ventana Tauri, usando pestaña:", error);
    }
    window.open(url, "_blank", "width=450,height=800");
  };

  const visibleFeed = feed.filter((item) => filter === "all" || item.kind === filter);

  let statusText = statusView.text;
  if (state === "connected" && status?.user) statusText = `Conectado a @${status.user}`;

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <div className="brand__mark">◎</div>
          <div>
            <h1>TikTok LIVE</h1>
            <p>Panel de control · overlay 3D</p>
          </div>
        </div>
        <nav className="nav">
          <button
            className={`nav__btn ${view === "panel" ? "nav__btn--active" : ""}`}
            onClick={() => setView("panel")}
          >
            Panel
          </button>
          <button
            className={`nav__btn ${view === "creator" ? "nav__btn--active" : ""}`}
            onClick={() => setView("creator")}
          >
            Creador
          </button>
          <button
            className={`nav__btn ${view === "roblox" ? "nav__btn--active" : ""}`}
            onClick={() => setView("roblox")}
          >
            Roblox
          </button>
          <button
            className={`nav__btn ${view === "assets" ? "nav__btn--active" : ""}`}
            onClick={() => setView("assets")}
          >
            Assets
          </button>
          <button
            className={`nav__btn ${view === "settings" ? "nav__btn--active" : ""}`}
            onClick={() => setView("settings")}
          >
            Ajustes
          </button>
        </nav>
        <div className="topbar__actions">
          <button
            className="btn btn--ghost btn--sm"
            onClick={() => checkUpdates(true)}
            disabled={updateState === "checking" || updateState === "downloading"}
          >
            {updateState === "checking" ? "Buscando…" : "Buscar actualizaciones"}
          </button>
          <span className={`pill ${engine === "ok" ? "pill--ok" : engine === "down" ? "pill--bad" : "pill--idle"}`}>
            <i className={`dot dot--${engine === "ok" ? "ok" : engine === "down" ? "bad" : "pending"}`} />
            {engine === "ok" ? "Motor activo" : engine === "down" ? "Motor sin conexión" : "Iniciando…"}
          </span>
        </div>
      </header>

      {engine === "down" && (
        <div className="banner banner--bad">
          <span>
            {engineHealth && !engineHealth.ok ? (
              engineHealth.missing?.length ? (
                <>
                  El motor local quedó incompleto: falta <code>{engineHealth.missing.join(", ")}</code>.
                  Reinstalá la app para reponerlo (tus ajustes y modelos se conservan).
                </>
              ) : (
                <>El motor local no está instalado en este equipo.</>
              )
            ) : (
              <>
                No se pudo conectar con el motor local en <code>127.0.0.1:{enginePort}</code>.
              </>
            )}
          </span>
          {engineHealth && !engineHealth.ok ? (
            <button className="btn btn--primary btn--sm" onClick={repairEngine}>
              Descargar instalador
            </button>
          ) : (
            <>
              <button className="btn btn--ghost btn--sm" onClick={restartEngine}>
                Reiniciar motor
              </button>
              <button className="btn btn--ghost btn--sm" onClick={() => window.location.reload()}>
                Reintentar
              </button>
            </>
          )}
        </div>
      )}

      {notice && <div className={`banner banner--${notice.tone}`}>{notice.text}</div>}

      {updateState === "available" && updateInfo && (
        <div className="banner banner--warn">
          <span>
            Nueva versión <strong>v{updateInfo.version}</strong> disponible.
          </span>
          <button className="btn btn--primary btn--sm" onClick={installUpdate}>
            Actualizar ahora
          </button>
        </div>
      )}

      {updateState === "downloading" && (
        <div className="banner banner--pending">
          <span>Descargando actualización… {updateProgress}%</span>
        </div>
      )}

      {updateState === "error" && (
        <div className="banner banner--bad">
          <span>{updateError}</span>
          <button className="btn btn--ghost btn--sm" onClick={installUpdate}>
            Reintentar
          </button>
        </div>
      )}

      {view === "panel" ? (
      <main className="grid">
        <div className="col">
          <section className="card">
            <div className="card__head">
              <div>
                <h2>Conexión al LIVE</h2>
                <p className="hint">Usuario que está transmitiendo ahora.</p>
              </div>
            </div>

            <label className="field">
              <span className="field__label">Usuario de TikTok</span>
              <div className="input-wrap">
                <span className="input-wrap__prefix">@</span>
                <input
                  className="input input--with-prefix"
                  value={user}
                  placeholder="tu_usuario"
                  spellCheck="false"
                  autoComplete="off"
                  disabled={running}
                  onChange={(event) => setUser(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !running) connectLive();
                  }}
                />
              </div>
            </label>

            <div className="actions">
              {running ? (
                <button className="btn btn--danger" onClick={disconnectLive} disabled={busy}>
                  {isDemo
                    ? "Detener demo"
                    : state === "connecting"
                      ? "Cancelar conexión"
                      : "Desconectar"}
                </button>
              ) : (
                <button className="btn btn--primary" onClick={connectLive} disabled={busy || engine === "down"}>
                  {busy ? "Conectando…" : "Conectar"}
                </button>
              )}
              {!running && (
                <button className="btn btn--ghost" onClick={toggleDemo} disabled={busy}>
                  {isDemo ? "Detener demo" : "Probar demo"}
                </button>
              )}
            </div>

            <div className="state-line">
              <i className={`dot dot--${statusView.tone}`} />
              <span className="state-line__text">{statusText}</span>
              {status?.room_id ? <span className="tag">sala {status.room_id}</span> : null}
              {isDemo ? <span className="tag tag--accent">demo</span> : null}
            </div>

            {status?.error ? <p className="error">{status.error}</p> : null}

            <button className="link" onClick={() => setView("settings")}>
              Configurar API key y ajustes
            </button>
          </section>

          <section className="card">
            <div className="card__head">
              <div>
                <h2>Ventana de stream</h2>
                <p className="hint">Se abre aparte, en vertical 9:16 y sin bordes, lista para OBS.</p>
              </div>
            </div>

            <label className="field">
              <span className="field__label">Juego / overlay</span>
              <select className="input" value={game} onChange={(event) => setGame(event.target.value)}>
                {GAMES.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>

            <button className="btn btn--secondary btn--block" onClick={launchStream}>
              Abrir ventana de stream
            </button>
            <p className="hint hint--mono">/game/index.html?game={game}</p>
          </section>
        </div>

        <div className="col">
          <section className="card card--activity">
            <div className="card__head">
              <div>
                <h2>Actividad</h2>
                <p className="hint">Lo que llega desde el LIVE.</p>
              </div>
              <span className={`pill pill--sm ${wsState === "open" ? "pill--ok" : "pill--warn"}`}>
                <i className={`dot dot--${wsState === "open" ? "ok" : "pending"}`} />
                {wsState === "open" ? "escuchando" : "reconectando"}
              </span>
            </div>

            <div className="stats">
              <div className="stat">
                <span>{counts.join}</span>
                <label>Entradas</label>
              </div>
              <div className="stat">
                <span>{counts.comment}</span>
                <label>Comentarios</label>
              </div>
              <div className="stat">
                <span>{counts.gift}</span>
                <label>Regalos</label>
              </div>
              <div className="stat">
                <span>{counts.like}</span>
                <label>Likes</label>
              </div>
            </div>

            <div className="toolbar">
              <select
                className="input input--sm"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
              >
                <option value="all">Todo</option>
                <option value="join">Entradas</option>
                <option value="comment">Comentarios</option>
                <option value="gift">Regalos</option>
                <option value="like">Likes</option>
                <option value="follow">Follows</option>
                <option value="action">Acciones</option>
                <option value="ai">IA</option>
              </select>
              <button
                className="btn btn--ghost btn--sm"
                onClick={resetFeed}
              >
                Limpiar
              </button>
            </div>

            <div className="feed">
              {visibleFeed.length === 0 ? (
                <p className="feed__empty">Esperando actividad del LIVE…</p>
              ) : (
                visibleFeed.map((item) => (
                  <div className="feed__item" key={item.id}>
                    <span className={`chip chip--${item.kind}`}>
                      {KIND_LABEL[item.kind] || item.kind}
                    </span>
                    <span className="feed__text">{item.text}</span>
                    <time>{clockTime(item.ts)}</time>
                  </div>
                ))
              )}
            </div>
          </section>
        </div>

        <div className="col col--wide">
          <section className="card">
            <div className="card__head">
              <div>
                <h2>Regalos → acciones</h2>
                <p className="hint">Qué hace cada regalo en el overlay.</p>
              </div>
              <button className="btn btn--ghost btn--sm" onClick={addRow}>
                + Fila
              </button>
            </div>

            <div className="map">
              {rows.length === 0 && <p className="hint">Todavía no hay regalos configurados.</p>}
              {rows.map((row) => (
                <div className="map__row" key={row.id}>
                  <input
                    className="input"
                    value={row.gift}
                    placeholder="Rose"
                    onChange={(event) => editRow(row.id, "gift", event.target.value)}
                  />
                  <span className="map__arrow">→</span>
                  <input
                    className="input"
                    value={row.action}
                    placeholder="burst"
                    onChange={(event) => editRow(row.id, "action", event.target.value)}
                  />
                  <button
                    className="icon-btn"
                    title="Quitar"
                    onClick={() => removeRow(row.id)}
                  >
                    ✕
                  </button>
                </div>
              ))}
            </div>

            <div className="actions actions--end">
              {saveMsg && <span className="hint">{saveMsg}</span>}
              <button className="btn btn--primary btn--sm" onClick={saveGifts}>
                Guardar cambios
              </button>
            </div>
          </section>
        </div>
      </main>
      ) : view === "creator" ? (
        <Creator enginePort={enginePort} engine={engine} />
      ) : view === "roblox" ? (
        <Roblox enginePort={enginePort} engine={engine} />
      ) : view === "assets" ? (
        <Assets enginePort={enginePort} engine={engine} />
      ) : (
        <Settings
          settings={settings}
          setSettings={setSettings}
          user={user}
          setUser={setUser}
          signKey={signKey}
          setSignKey={setSignKey}
          running={running}
          busy={busy}
          state={state}
          statusText={statusText}
          isDemo={isDemo}
          onConnect={connectLive}
          onDisconnect={disconnectLive}
          onToggleDemo={toggleDemo}
          onSave={saveSettings}
          saveMsg={settingsMsg}
          rows={rows}
          editRow={editRow}
          addRow={addRow}
          removeRow={removeRow}
          saveGifts={saveGifts}
          giftMsg={saveMsg}
          game={game}
          setGame={setGame}
          gameOptions={GAMES}
          engine={engine}
          enginePort={enginePort}
          onPreview={() => request("/api/preview")}
          onCheckUpdates={checkUpdates}
          updateState={updateState}
          updateInfo={updateInfo}
          installUpdate={installUpdate}
          updateProgress={updateProgress}
        />
      )}

      <footer className="footer">
        Motor local en 127.0.0.1:{enginePort} · el overlay reacciona a los regalos según este mapeo.
      </footer>
    </div>
  );
}
