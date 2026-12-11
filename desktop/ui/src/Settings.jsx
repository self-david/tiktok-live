import React, { useEffect, useRef, useState } from "react";
import { ANIMATION_OPTIONS, SOUND_OPTIONS, playSound } from "./sounds";

const SECTIONS = [
  { id: "conexion", label: "Conexión" },
  { id: "regalos", label: "Regalos" },
  { id: "animaciones", label: "Animaciones" },
  { id: "sonidos", label: "Sonidos" },
  { id: "audio", label: "Audio" },
  { id: "ia", label: "IA" },
  { id: "voz", label: "Voz" },
  { id: "general", label: "General" },
];

const EVENT_LABEL = {
  join: "Entrada",
  comment: "Comentario",
  gift: "Regalo (sin acción)",
  like: "Like",
  follow: "Follow",
  action: "Acción de regalo",
};

function Percent({ value }) {
  return <span className="range-value">{Math.round(value * 100)}%</span>;
}

export default function Settings({
  settings,
  setSettings,
  user,
  setUser,
  signKey,
  setSignKey,
  running,
  busy,
  state,
  statusText,
  isDemo,
  onConnect,
  onDisconnect,
  onToggleDemo,
  onSave,
  saveMsg,
  rows,
  editRow,
  addRow,
  removeRow,
  saveGifts,
  giftMsg,
  game,
  setGame,
  gameOptions,
  engine,
  enginePort,
  onPreview,
  onCheckUpdates,
  updateState,
  updateInfo,
  installUpdate,
  updateProgress,
}) {
  const [section, setSection] = useState("conexion");
  const [aiStatus, setAiStatus] = useState(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiError, setAiError] = useState("");
  const [aiTest, setAiTest] = useState("");
  const [aiTesting, setAiTesting] = useState(false);
  const [aiActionMsg, setAiActionMsg] = useState("");
  const [providerModal, setProviderModal] = useState("");
  const [groq, setGroq] = useState(null);
  const [groqName, setGroqName] = useState("");
  const [groqKey, setGroqKey] = useState("");
  const [groqMsg, setGroqMsg] = useState("");
  const [groqTest, setGroqTest] = useState("");
  const [groqBusy, setGroqBusy] = useState(false);
  const [gemini, setGemini] = useState(null);
  const [geminiName, setGeminiName] = useState("");
  const [geminiKey, setGeminiKey] = useState("");
  const [geminiMsg, setGeminiMsg] = useState("");
  const [geminiTest, setGeminiTest] = useState("");
  const [geminiBusy, setGeminiBusy] = useState(false);
  const [ttsStatus, setTtsStatus] = useState(null);
  const [ttsLoading, setTtsLoading] = useState(false);
  const [ttsMsg, setTtsMsg] = useState("");
  const [ttsTesting, setTtsTesting] = useState(false);
  // La preview anterior se corta antes de crear otra: no quedan audios vivos.
  const clipRef = useRef(null);

  const stopClip = () => {
    if (!clipRef.current) return;
    clipRef.current.pause();
    clipRef.current.src = "";
    clipRef.current = null;
  };

  useEffect(() => stopClip, []);

  const set = (path, value) => {
    setSettings((prev) => {
      const next = JSON.parse(JSON.stringify(prev));
      const keys = path.split(".");
      let node = next;
      for (const key of keys.slice(0, -1)) {
        if (!node[key] || typeof node[key] !== "object") node[key] = {};
        node = node[key];
      }
      node[keys[keys.length - 1]] = value;
      return next;
    });
  };

  const sounds = settings.sounds || {};
  const animations = settings.animations || {};
  const audio = settings.audio || { master: 0.8, muted: false };
  const ai = settings.ai || {};
  const aiApi = `http://127.0.0.1:${enginePort || 8799}`;
  const aiPull = aiStatus?.pull || {};
  const aiRunning = Boolean(aiStatus?.running);
  const aiInstalled = Boolean(aiStatus?.installed);
  const aiRemote = Boolean(aiStatus?.remote);
  const aiGroq = String(ai.model || "").startsWith("groq/");
  const aiGemini = String(ai.model || "").startsWith("gemini/");
  const aiCloud = aiGroq || aiGemini;
  const aiProvider = ai.provider || "local";
  const aiModelOptions = [
    ...(aiStatus?.models || []),
    ...(aiStatus?.groq?.models || []),
    ...(aiStatus?.gemini?.models || []),
  ];
  // Un motor viejo contesta 404 sin el campo `installed`: no se puede asegurar
  // que Ollama falte, así que no se anuncia como "no instalado".
  const aiStale =
    Boolean(aiStatus) && typeof aiStatus.installed === "undefined";
  const aiNeedsInstall =
    Boolean(aiStatus) && !aiStale && !aiInstalled && !aiRemote;
  const aiTooltip = aiRunning
    ? "Conectado"
    : aiStale
      ? "Motor desactualizado"
      : aiInstalled
        ? "Instalado, sin servicio"
        : aiRemote
          ? "Sin conexión"
          : "No instalado";
  const aiTone = aiRunning ? "ok" : aiInstalled || aiStale ? "warn" : "bad";

  const formatBytes = (value) => {
    const bytes = Number(value) || 0;
    if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
    if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(0)} MB`;
    return `${bytes} B`;
  };

  const loadAiStatus = async (baseUrl = ai.base_url) => {
    setAiLoading(true);
    try {
      const query = baseUrl ? `?base_url=${encodeURIComponent(baseUrl)}` : "";
      const response = await fetch(`${aiApi}/api/ollama/status${query}`, {
        cache: "no-store",
      });
      const data = await response.json();
      setAiStatus(data);
      setAiError(data.error || "");
    } catch {
      setAiStatus(null);
      setAiError("El motor local no responde. Iniciá la app o reintentá.");
    } finally {
      setAiLoading(false);
    }
  };

  const openOllamaInstall = async () => {
    setAiActionMsg("");
    try {
      await fetch(`${aiApi}/api/ollama/install`, { method: "POST" });
      setAiActionMsg(
        "Abrí la página de descarga, instalá Ollama, abrilo y volvé a Reintentar."
      );
    } catch {
      setAiActionMsg("No se pudo abrir la página. Entrá a ollama.com/download.");
    }
  };

  const pullAiModel = async () => {
    const model = String(ai.model || "").trim();
    if (!model) {
      setAiActionMsg("Escribí el nombre del modelo antes de descargarlo.");
      return;
    }
    setAiActionMsg("Iniciando descarga…");
    try {
      const response = await fetch(`${aiApi}/api/ollama/pull`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model }),
      });
      const data = await response.json();
      if (!data.ok) {
        setAiActionMsg(data.error || "No se pudo iniciar la descarga.");
        return;
      }
      setAiActionMsg(`Descargando ${model}…`);
      loadAiStatus(ai.base_url);
    } catch {
      setAiActionMsg("No se pudo iniciar la descarga. Revisá que Ollama esté abierto.");
    }
  };

  const loadGroqStatus = async () => {
    try {
      const response = await fetch(`${aiApi}/api/groq/status`, { cache: "no-store" });
      setGroq(await response.json());
    } catch {
      setGroq(null);
    }
  };

  const addGroqKey = async () => {
    const name = groqName.trim();
    const key = groqKey.trim();
    if (!name || !key) {
      setGroqMsg("Completá el nombre y la API key.");
      return;
    }
    setGroqBusy(true);
    setGroqMsg("");
    try {
      const response = await fetch(`${aiApi}/api/groq/keys`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, key }),
      });
      const data = await response.json();
      if (!data.ok) {
        setGroqMsg(data.error || "No se pudo guardar la key.");
        return;
      }
      setGroq(data.groq || null);
      setGroqName("");
      setGroqKey("");
      setGroqMsg("Key guardada. Ya aparece como modelo groq/ en Creador y Roblox.");
      loadAiStatus(ai.base_url);
    } catch {
      setGroqMsg("El motor local no responde.");
    } finally {
      setGroqBusy(false);
    }
  };

  const removeGroqKey = async (name) => {
    setGroqBusy(true);
    setGroqMsg("");
    try {
      const response = await fetch(`${aiApi}/api/groq/keys/${encodeURIComponent(name)}`, {
        method: "DELETE",
      });
      const data = await response.json();
      if (!data.ok) {
        setGroqMsg(data.error || "No se pudo borrar la key.");
        return;
      }
      setGroq(data.groq || null);
      setGroqMsg("Key borrada.");
    } catch {
      setGroqMsg("El motor local no responde.");
    } finally {
      setGroqBusy(false);
    }
  };

  const testGroq = async () => {
    setGroqBusy(true);
    setGroqTest("");
    setGroqMsg("");
    try {
      const model = String(ai.model || "").startsWith("groq/")
        ? ai.model
        : (groq?.models || [])[0] || "";
      const response = await fetch(`${aiApi}/api/groq/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model }),
      });
      const data = await response.json();
      if (!data.ok) {
        setGroqTest(`Error: ${data.error || "No se pudo generar la respuesta."}`);
      } else {
        setGroqTest(`${data.model} → ${String(data.text || "").trim()}`);
      }
    } catch {
      setGroqTest("El motor local no responde.");
    } finally {
      setGroqBusy(false);
    }
  };

  const setProvider = (provider) => {
    const options =
      provider === "groq"
        ? aiStatus?.groq?.models || []
        : provider === "gemini"
          ? aiStatus?.gemini?.models || []
          : aiStatus?.models || [];
    setSettings((prev) => {
      const next = JSON.parse(JSON.stringify(prev));
      next.ai = next.ai || {};
      next.ai.provider = provider;
      // El modelo del otro proveedor no sirve acá: se elige el primero que haya.
      const current = String(next.ai.model || "");
      const fits =
        provider === "groq"
          ? current.startsWith("groq/")
          : provider === "gemini"
            ? current.startsWith("gemini/")
            : !current.startsWith("groq/") && !current.startsWith("gemini/");
      if (!fits) {
        // Sin keys todavía no hay lista: se deja un nombre válido del proveedor.
        next.ai.model =
          options[0] ||
          (provider === "groq"
            ? "groq/llama-3.3-70b-versatile"
            : provider === "gemini"
              ? "gemini/gemini-2.5-flash"
              : "");
      }
      return next;
    });
    if (provider === "gemini") loadGeminiStatus();
  };

  const loadGeminiStatus = async () => {
    try {
      const response = await fetch(`${aiApi}/api/gemini/status`, { cache: "no-store" });
      setGemini(await response.json());
    } catch {
      setGemini(null);
    }
  };

  const addGeminiKey = async () => {
    const name = geminiName.trim();
    const key = geminiKey.trim();
    if (!name || !key) {
      setGeminiMsg("Completá el nombre y la API key.");
      return;
    }
    setGeminiBusy(true);
    setGeminiMsg("");
    try {
      const response = await fetch(`${aiApi}/api/gemini/keys`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, key }),
      });
      const data = await response.json();
      if (!data.ok) {
        setGeminiMsg(data.error || "No se pudo guardar la key.");
        return;
      }
      setGemini(data.gemini || null);
      setGeminiName("");
      setGeminiKey("");
      setGeminiMsg("Key guardada. Ya aparece como modelo gemini/ en Creador y Roblox.");
      loadAiStatus(ai.base_url);
    } catch {
      setGeminiMsg("El motor local no responde.");
    } finally {
      setGeminiBusy(false);
    }
  };

  const removeGeminiKey = async (name) => {
    setGeminiBusy(true);
    setGeminiMsg("");
    try {
      const response = await fetch(`${aiApi}/api/gemini/keys/${encodeURIComponent(name)}`, {
        method: "DELETE",
      });
      const data = await response.json();
      if (!data.ok) {
        setGeminiMsg(data.error || "No se pudo borrar la key.");
        return;
      }
      setGemini(data.gemini || null);
      setGeminiMsg("Key borrada.");
    } catch {
      setGeminiMsg("El motor local no responde.");
    } finally {
      setGeminiBusy(false);
    }
  };

  const testGemini = async () => {
    setGeminiBusy(true);
    setGeminiTest("");
    setGeminiMsg("");
    try {
      const model = String(ai.model || "").startsWith("gemini/")
        ? ai.model
        : (gemini?.models || [])[0] || "";
      const response = await fetch(`${aiApi}/api/gemini/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model }),
      });
      const data = await response.json();
      if (!data.ok) {
        setGeminiTest(`Error: ${data.error || "No se pudo generar la respuesta."}`);
      } else {
        setGeminiTest(`${data.model} → ${String(data.text || "").trim()}`);
      }
    } catch {
      setGeminiTest("El motor local no responde.");
    } finally {
      setGeminiBusy(false);
    }
  };

  const testAi = async () => {
    setAiTesting(true);
    setAiTest("");
    setAiActionMsg("");
    try {
      const response = await fetch(`${aiApi}/api/ollama/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ai,
          prompt: 'Comentario de @test: "¡Hola! ¿Qué se cocina hoy?"',
        }),
      });
      const data = await response.json();
      if (!data.ok) {
        setAiTest(`Error: ${data.error || "No se pudo generar la respuesta."}`);
      } else {
        setAiTest(String(data.text || "").trim());
      }
    } catch {
      setAiTest("El motor local no responde. Iniciá la app y reintentá.");
    } finally {
      setAiTesting(false);
    }
  };

  const toggleAiEvent = (kind) => {
    const current = Array.isArray(ai.respond_to) ? ai.respond_to : [];
    const next = current.includes(kind)
      ? current.filter((item) => item !== kind)
      : [...current, kind];
    set("ai.respond_to", next);
  };

  const tts = settings.tts || {};
  const ttsEngine = ttsStatus?.engines?.[tts.engine] || {};
  const ttsDownload = ttsStatus?.download || {};
  const ttsReady = Boolean(ttsStatus?.runtime && ttsEngine.ready);
  const ttsTone = !ttsStatus
    ? "idle"
    : !ttsStatus.runtime
      ? "bad"
      : ttsEngine.ready
        ? "ok"
        : "warn";
  const VOICE_LABELS = {
    ef_dora: "Español · femenina (Dora)",
    em_alex: "Español · masculina (Alex)",
    em_santa: "Español · masculina (Santa)",
  };
  const voiceLabel = (voice) =>
    VOICE_LABELS[voice] || `${voice} · ${voice.startsWith("F") ? "femenina" : "masculina"}`;
  const TTS_LANGS = [
    ["es", "Español"],
    ["en", "Inglés"],
    ["pt", "Portugués"],
    ["it", "Italiano"],
    ["fr", "Francés"],
    ["de", "Alemán"],
    ["ja", "Japonés"],
    ["ko", "Coreano"],
    ["hi", "Hindi"],
    ["ru", "Ruso"],
  ];

  const loadTtsStatus = async () => {
    setTtsLoading(true);
    try {
      const response = await fetch(`${aiApi}/api/tts/status`, { cache: "no-store" });
      setTtsStatus(await response.json());
    } catch {
      setTtsStatus(null);
    } finally {
      setTtsLoading(false);
    }
  };

  const downloadTtsModel = async () => {
    setTtsMsg("Iniciando descarga…");
    try {
      const response = await fetch(`${aiApi}/api/tts/download`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ engine: tts.engine }),
      });
      const data = await response.json();
      if (!data.ok) {
        setTtsMsg(data.error || "No se pudo iniciar la descarga.");
        return;
      }
      setTtsMsg("Descargando el modelo de voz…");
      loadTtsStatus();
    } catch {
      setTtsMsg("El motor local no responde.");
    }
  };

  const testTts = async () => {
    setTtsTesting(true);
    setTtsMsg("");
    try {
      const response = await fetch(`${aiApi}/api/tts/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tts }),
      });
      const data = await response.json();
      if (!data.ok) {
        setTtsMsg(data.error || "No se pudo generar la voz.");
        return;
      }
      setTtsMsg(`Voz generada en ${data.ms || 0} ms · ${data.engine} / ${data.voice}`);
      stopClip();
      const clip = new Audio(`${aiApi}${data.url}`);
      clipRef.current = clip;
      clip.volume = Math.max(
        0,
        Math.min(1, (tts.volume ?? 0.9) * (settings.audio?.master ?? 1))
      );
      clip
        .play()
        .catch(() => setTtsMsg("Se generó el audio pero el navegador bloqueó la reproducción."));
    } catch {
      setTtsMsg("El motor local no responde.");
    } finally {
      setTtsTesting(false);
    }
  };

  useEffect(() => {
    if (section !== "voz") return undefined;
    loadTtsStatus();
    const id = setInterval(loadTtsStatus, 5000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [section, tts.engine, enginePort]);

  useEffect(() => {
    if (section !== "voz" || !ttsDownload.running) return undefined;
    const id = setInterval(loadTtsStatus, 1500);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [section, ttsDownload.running, enginePort]);

  // Groq y Gemini comparten la vista IA: se consultan al entrar y al abrir su modal.
  useEffect(() => {
    if (section !== "ia" && !providerModal) return undefined;
    loadGroqStatus();
    loadGeminiStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [section, providerModal, enginePort]);

  useEffect(() => {
    if (section !== "ia") return undefined;
    loadAiStatus(ai.base_url);
    const id = setInterval(() => loadAiStatus(ai.base_url), 5000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [section, ai.base_url, enginePort]);

  useEffect(() => {
    if (section !== "ia" || !aiPull.running) return undefined;
    const id = setInterval(() => loadAiStatus(ai.base_url), 1500);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [section, aiPull.running, ai.base_url, enginePort]);

  return (
    <main className="settings">
      <div className="settings__head">
        <div>
          <h2>Ajustes</h2>
          <p className="hint">Conexión, regalos, animaciones, sonidos y audio del overlay.</p>
        </div>
        <div className="actions">
          {saveMsg && <span className="hint">{saveMsg}</span>}
          <button className="btn btn--primary" onClick={() => onSave()} disabled={busy}>
            Guardar ajustes
          </button>
        </div>
      </div>

      <div className="settings__tabs" role="tablist">
        {SECTIONS.map((item) => (
          <button
            key={item.id}
            role="tab"
            aria-selected={section === item.id}
            className={`settings__tab ${section === item.id ? "settings__tab--active" : ""}`}
            onClick={() => setSection(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      {section === "conexion" && (
        <section className="card settings-card">
          <div className="card__head">
            <div>
              <h2>Conexión al LIVE</h2>
              <p className="hint">
                La API key se guarda al escribirla y también con el botón. Sin key se usa la
                firma anónima, que tiene límite de solicitudes.
              </p>
            </div>
            <span className={`pill pill--sm ${engine === "ok" ? "pill--ok" : "pill--bad"}`}>
              <i className={`dot dot--${engine === "ok" ? "ok" : "bad"}`} />
              {engine === "ok" ? "Motor activo" : "Motor sin conexión"}
            </span>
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
              />
            </div>
          </label>

          <label className="field">
            <span className="field__label">API key de firma · EulerStream</span>
            <input
              className="input"
              type="password"
              value={signKey}
              placeholder="Sign API key"
              spellCheck="false"
              autoComplete="off"
              onChange={(event) => setSignKey(event.target.value)}
            />
            <span className="hint">
              {settings.tiktok?.has_sign_api_key
                ? "Hay una key guardada. Dejá el campo vacío para conservarla o escribí otra para reemplazarla."
                : "Se guarda en el motor, nunca se muestra de vuelta. Podés pegarla y cerrar la app: queda guardada."}
            </span>
          </label>

          {settings.tiktok?.has_sign_api_key && (
            <button
              className="btn btn--ghost btn--sm"
              onClick={() => onSave({ clearSignKey: true })}
              disabled={busy}
            >
              Quitar key guardada
            </button>
          )}

          <div className="actions">
            <button className="btn btn--secondary" onClick={() => onSave()}>
              Guardar credenciales
            </button>
            {running ? (
              <button className="btn btn--danger" onClick={onDisconnect} disabled={busy}>
                {isDemo ? "Detener demo" : state === "connecting" ? "Cancelar conexión" : "Desconectar"}
              </button>
            ) : (
              <button
                className="btn btn--primary"
                onClick={onConnect}
                disabled={busy || engine === "down"}
              >
                {busy ? "Conectando…" : "Conectar"}
              </button>
            )}
            {!running && (
              <button className="btn btn--ghost" onClick={onToggleDemo} disabled={busy}>
                Probar demo
              </button>
            )}
          </div>

          <div className="state-line">
            <i className={`dot dot--${running ? "ok" : "muted"}`} />
            <span className="state-line__text">{statusText}</span>
            {isDemo ? <span className="tag tag--accent">demo</span> : null}
          </div>
        </section>
      )}

      {section === "regalos" && (
        <section className="card settings-card">
          <div className="card__head">
            <div>
              <h2>Regalos → acciones</h2>
              <p className="hint">
                Qué hace cada regalo en el overlay. Acciones disponibles: burst, shockwave,
                heal, spin, cheer.
              </p>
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
                <button className="icon-btn" title="Quitar" onClick={() => removeRow(row.id)}>
                  ✕
                </button>
              </div>
            ))}
          </div>

          <div className="actions actions--end">
            {giftMsg && <span className="hint">{giftMsg}</span>}
            <button className="btn btn--primary btn--sm" onClick={saveGifts}>
              Guardar regalos
            </button>
          </div>
        </section>
      )}

      {section === "animaciones" && (
        <section className="card settings-card">
          <div className="card__head">
            <div>
              <h2>Animaciones del overlay</h2>
              <p className="hint">
                Alerta que aparece cuando un regalo dispara una acción. Es independiente de la
                animación del juego.
              </p>
            </div>
            <button className="btn btn--secondary btn--sm" onClick={onPreview}>
              Probar en overlay
            </button>
          </div>

          <label className="check-row">
            <input
              type="checkbox"
              checked={Boolean(animations.enabled)}
              onChange={(event) => set("animations.enabled", event.target.checked)}
            />
            <span>Mostrar alertas de regalos</span>
          </label>

          <label className="field">
            <span className="field__label">Estilo</span>
            <select
              className="input"
              value={animations.style}
              onChange={(event) => set("animations.style", event.target.value)}
              disabled={!animations.enabled}
            >
              {ANIMATION_OPTIONS.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span className="field__label">
              Duración <Percent value={(animations.duration || 1.8) / 8} />
            </span>
            <input
              className="range"
              type="range"
              min="0.4"
              max="8"
              step="0.2"
              value={animations.duration || 1.8}
              onChange={(event) => set("animations.duration", Number(event.target.value))}
              disabled={!animations.enabled}
            />
            <span className="hint">{(animations.duration || 1.8).toFixed(1)} segundos</span>
          </label>

          <label className="field">
            <span className="field__label">
              Intensidad <Percent value={animations.intensity || 0} />
            </span>
            <input
              className="range"
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={animations.intensity || 0}
              onChange={(event) => set("animations.intensity", Number(event.target.value))}
              disabled={!animations.enabled}
            />
          </label>
        </section>
      )}

      {section === "sonidos" && (
        <section className="card settings-card">
          <div className="card__head">
            <div>
              <h2>Sonidos por evento</h2>
              <p className="hint">
                Se reproducen en la ventana de stream. El audio necesita un clic en el overlay
                la primera vez.
              </p>
            </div>
            <button
              className="btn btn--secondary btn--sm"
              onClick={() =>
                playSound(
                  sounds.action?.sound || "chime",
                  sounds.action?.volume ?? 0.9,
                  audio.master,
                  audio.muted
                )
              }
            >
              Probar acción
            </button>
          </div>

          <div className="sound-list">
            {Object.keys(EVENT_LABEL).map((event) => {
              const item = sounds[event] || { sound: "none", volume: 0.7 };
              return (
                <div className="sound-row" key={event}>
                  <span className="sound-row__label">{EVENT_LABEL[event]}</span>
                  <select
                    className="input input--sm"
                    value={item.sound}
                    onChange={(changeEvent) =>
                      set(`sounds.${event}.sound`, changeEvent.target.value)
                    }
                  >
                    {SOUND_OPTIONS.map((option) => (
                      <option key={option.id} value={option.id}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                  <input
                    className="range"
                    type="range"
                    min="0"
                    max="1"
                    step="0.05"
                    value={item.volume}
                    onChange={(changeEvent) =>
                      set(`sounds.${event}.volume`, Number(changeEvent.target.value))
                    }
                  />
                  <span className="sound-row__volume">{Math.round(item.volume * 100)}%</span>
                  <button
                    className="btn btn--ghost btn--sm"
                    onClick={() =>
                      playSound(item.sound, item.volume, audio.master, audio.muted)
                    }
                  >
                    Probar
                  </button>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {section === "audio" && (
        <section className="card settings-card">
          <div className="card__head">
            <div>
              <h2>Audio general</h2>
              <p className="hint">Volumen maestro y silencio para todos los sonidos del overlay.</p>
            </div>
            <button
              className="btn btn--secondary btn--sm"
              onClick={() =>
                playSound("chime", 1, audio.master, audio.muted)
              }
            >
              Probar audio
            </button>
          </div>

          <label className="field">
            <span className="field__label">
              Volumen maestro <Percent value={audio.master} />
            </span>
            <input
              className="range"
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={audio.master}
              onChange={(event) => set("audio.master", Number(event.target.value))}
            />
          </label>

          <label className="check-row">
            <input
              type="checkbox"
              checked={Boolean(audio.muted)}
              onChange={(event) => set("audio.muted", event.target.checked)}
            />
            <span>Silenciar todo</span>
          </label>
        </section>
      )}

      {section === "ia" && (
        <>
        <section className="card settings-card">
          <div className="card__head">
            <div>
              <h2>IA · proveedor y modelo</h2>
              <p className="hint">
                Un solo lugar para los tres proveedores. Elegí uno y configurá sus keys en el
                modal. El que uses también escribe en Creador y Roblox.
              </p>
            </div>
            <span className={`pill pill--sm pill--${aiTone}`}>
              <i className={`dot dot--${aiTone}`} />
              {aiLoading && !aiStatus ? "Consultando…" : aiTooltip}
            </span>
          </div>

          <div className="provider-grid">
            <article className={`provider-card ${aiProvider === "local" ? "provider-card--active" : ""}`}>
              <div className="provider-card__head">
                <strong>Local (Ollama)</strong>
                <span className={`pill pill--sm pill--${aiRunning ? "ok" : aiInstalled || aiStale ? "warn" : "bad"}`}>
                  <i className={`dot dot--${aiRunning ? "ok" : aiInstalled || aiStale ? "pending" : "bad"}`} />
                  {aiLoading && !aiStatus ? "…" : aiRunning ? "Activo" : aiInstalled ? "Sin servicio" : aiRemote ? "Sin conexión" : "No instalado"}
                </span>
              </div>
              <p className="hint">
                {aiStatus?.models?.length
                  ? `${aiStatus.models.length} modelo(s) instalados`
                  : "Gratis y sin internet. Necesita Ollama instalado."}
              </p>
              <div className="actions">
                <button
                  className={`btn btn--sm ${aiProvider === "local" ? "btn--primary" : "btn--secondary"}`}
                  onClick={() => setProvider("local")}
                >
                  {aiProvider === "local" ? "En uso" : "Usar"}
                </button>
                <button className="btn btn--ghost btn--sm" onClick={() => setProviderModal("local")}>
                  Configurar
                </button>
              </div>
            </article>

            <article className={`provider-card ${aiProvider === "groq" ? "provider-card--active" : ""}`}>
              <div className="provider-card__head">
                <strong>Groq (API)</strong>
                <span className={`pill pill--sm pill--${groq?.configured ? "ok" : "idle"}`}>
                  <i className={`dot dot--${groq?.configured ? "ok" : "idle"}`} />
                  {groq ? `${groq.keys?.length || 0} key(s)` : "…"}
                </span>
              </div>
              <p className="hint">
                {groq?.models?.length
                  ? `${groq.models.length} modelos en la nube`
                  : "Rápido y sin gastar CPU. Necesita una key."}
              </p>
              <div className="actions">
                <button
                  className={`btn btn--sm ${aiProvider === "groq" ? "btn--primary" : "btn--secondary"}`}
                  onClick={() => setProvider("groq")}
                >
                  {aiProvider === "groq" ? "En uso" : "Usar"}
                </button>
                <button className="btn btn--ghost btn--sm" onClick={() => setProviderModal("groq")}>
                  Configurar
                </button>
              </div>
            </article>

            <article className={`provider-card ${aiProvider === "gemini" ? "provider-card--active" : ""}`}>
              <div className="provider-card__head">
                <strong>Gemini (API)</strong>
                <span className={`pill pill--sm pill--${gemini?.configured ? "ok" : "idle"}`}>
                  <i className={`dot dot--${gemini?.configured ? "ok" : "idle"}`} />
                  {gemini ? `${gemini.keys?.length || 0} key(s)` : "…"}
                </span>
              </div>
              <p className="hint">
                {gemini?.models?.length
                  ? `${gemini.models.length} modelos en la nube`
                  : "API de Google. Necesita una key."}
              </p>
              <div className="actions">
                <button
                  className={`btn btn--sm ${aiProvider === "gemini" ? "btn--primary" : "btn--secondary"}`}
                  onClick={() => setProvider("gemini")}
                >
                  {aiProvider === "gemini" ? "En uso" : "Usar"}
                </button>
                <button className="btn btn--ghost btn--sm" onClick={() => setProviderModal("gemini")}>
                  Configurar
                </button>
              </div>
            </article>
          </div>

          {!aiStatus && aiError && (
            <div className="ai-warning ai-warning--bad">{aiError}</div>
          )}

          <label className="field">
            <span className="field__label">Modelo para el co-host del LIVE</span>
            <div className="ai-model-row">
              <input
                className="input"
                list="ollama-models"
                value={ai.model || ""}
                placeholder="nemotron-3.5-bolt:e4b"
                spellCheck="false"
                onChange={(event) => set("ai.model", event.target.value)}
              />
              <datalist id="ollama-models">
                {aiModelOptions.map((model) => (
                  <option key={model} value={model} />
                ))}
              </datalist>
              <button
                className="btn btn--ghost btn--sm"
                onClick={() => loadAiStatus(ai.base_url)}
                disabled={aiLoading}
              >
                Actualizar
              </button>
            </div>
            <span className="hint">
              El modelo toma el prefijo del proveedor elegido.
              {aiModelOptions.length
                ? ` Disponibles: ${aiModelOptions.slice(0, 4).join(", ")}${
                    aiModelOptions.length > 4 ? "…" : ""
                  }`
                : ""}
            </span>
          </label>

          <label className="check-row">
            <input
              type="checkbox"
              checked={Boolean(ai.enabled)}
              onChange={(event) => set("ai.enabled", event.target.checked)}
            />
            <span>Responder en el LIVE (leer entradas y generar texto)</span>
          </label>

          <label className="field">
            <span className="field__label">Personalidad / prompt del sistema</span>
            <textarea
              className="input ai-textarea"
              value={ai.system_prompt || ""}
              onChange={(event) => set("ai.system_prompt", event.target.value)}
            />
            <span className="hint">
              El modelo recibe el contexto reciente y el evento actual; respondé en 1 o 2 frases.
            </span>
          </label>

          <div className="field">
            <span className="field__label">Leer estas entradas</span>
            <div className="actions">
              {[
                ["comment", "Comentarios"],
                ["join", "Entradas"],
                ["gift", "Regalos"],
              ].map(([kind, label]) => (
                <label className="check-row" key={kind} style={{ margin: 0 }}>
                  <input
                    type="checkbox"
                    checked={(ai.respond_to || []).includes(kind)}
                    onChange={() => toggleAiEvent(kind)}
                  />
                  <span>{label}</span>
                </label>
              ))}
            </div>
          </div>

          <label className="field">
            <span className="field__label">
              Temperatura{" "}
              <span className="range-value">
                {Number(ai.temperature || 0).toFixed(2)}
              </span>
            </span>
            <input
              className="range"
              type="range"
              min="0"
              max="1.5"
              step="0.05"
              value={ai.temperature ?? 0.7}
              onChange={(event) => set("ai.temperature", Number(event.target.value))}
            />
          </label>

          <label className="field">
            <span className="field__label">Máximo de tokens</span>
            <input
              className="input"
              type="number"
              min="16"
              max="1024"
              step="8"
              value={ai.max_tokens ?? 120}
              onChange={(event) => set("ai.max_tokens", Number(event.target.value))}
            />
            <span className="hint">Más tokens = respuestas más largas y lentas.</span>
          </label>

          <label className="field">
            <span className="field__label">
              Espera entre respuestas{" "}
              <span className="range-value">{Number(ai.cooldown || 0).toFixed(1)} s</span>
            </span>
            <input
              className="range"
              type="range"
              min="0"
              max="20"
              step="0.5"
              value={ai.cooldown ?? 5}
              onChange={(event) => set("ai.cooldown", Number(event.target.value))}
            />
            <span className="hint">Evita que el modelo responda a cada comentario sin pausa.</span>
          </label>

          <div className="actions">
            <button className="btn btn--primary" onClick={() => onSave()} disabled={busy}>
              Guardar ajustes
            </button>
            <button
              className="btn btn--secondary"
              onClick={testAi}
              disabled={
                aiTesting ||
                (!aiRunning &&
                  !(aiStatus?.groq?.models || []).length &&
                  !(aiStatus?.gemini?.models || []).length)
              }
            >
              {aiTesting ? "Generando…" : "Probar respuesta"}
            </button>
            <button
              className="btn btn--ghost"
              onClick={() => loadAiStatus(ai.base_url)}
              disabled={aiLoading}
            >
              {aiLoading ? "Consultando…" : "Reintentar"}
            </button>
          </div>

          {aiActionMsg && <p className="hint">{aiActionMsg}</p>}
          {aiTest && (
            <div className="ai-result">
              <span>Respuesta generada</span>
              {aiTest}
            </div>
          )}
          {aiError && aiRunning && <p className="hint">{aiError}</p>}
          <p className="hint">
            La generación corre en tu equipo con Ollama o en la nube con Groq o Gemini. El texto se
            muestra en el overlay y en el panel; no se publica automáticamente en el chat de
            TikTok.
          </p>
        </section>

        {providerModal === "local" && (
          <div className="modal" onClick={() => setProviderModal("")}>
            <div className="modal__panel" onClick={(event) => event.stopPropagation()}>
              <div className="modal__head">
                <div>
                  <h2>Ollama · IA local</h2>
                  <p className="hint">
                    Corre en tu equipo, sin internet. Instalá Ollama y bajá un modelo una sola vez.
                  </p>
                </div>
                <button className="btn btn--ghost btn--sm" onClick={() => setProviderModal("")}>
                  Cerrar
                </button>
              </div>

              <div className="modal__body">
                <div className="ai-status-grid">
                  <div className="ai-status">
                    <span>Servicio</span>
                    <strong>{aiRunning ? aiStatus.version || "Ollama activo" : aiTooltip}</strong>
                  </div>
                  <div className="ai-status">
                    <span>Modelos instalados</span>
                    <strong>{aiStatus?.models?.length || 0}</strong>
                  </div>
                  <div className="ai-status">
                    <span>Endpoint</span>
                    <strong>{aiStatus?.base_url || ai.base_url}</strong>
                  </div>
                </div>

                {aiStale && (
                  <div className="ai-warning">
                    <strong>El motor que está corriendo es anterior a esta versión.</strong> No
                    informa el estado de Ollama. Cerrá y volvé a abrir la app para que arranque el
                    motor nuevo.
                  </div>
                )}

                {aiNeedsInstall && (
                  <>
                    <div className="ai-warning ai-warning--bad">
                      <strong>Ollama no está instalado.</strong> La IA local necesita Ollama para
                      correr el modelo.
                    </div>
                    <div className="actions">
                      <button className="btn btn--primary" onClick={openOllamaInstall}>
                        Descargar Ollama
                      </button>
                      <a
                        className="link"
                        href="https://ollama.com/download"
                        target="_blank"
                        rel="noreferrer"
                      >
                        ollama.com/download
                      </a>
                    </div>
                  </>
                )}

                {aiStatus && !aiNeedsInstall && !aiRunning && (
                  <div className="ai-warning">
                    {aiStatus.error || "Ollama está instalado pero el servicio no responde."}
                    <br />
                    Abrí Ollama (o ejecutá <code>ollama serve</code>) y reintentá.
                  </div>
                )}

                <label className="field">
                  <span className="field__label">URL de Ollama</span>
                  <input
                    className="input"
                    value={ai.base_url || ""}
                    placeholder="http://127.0.0.1:11434"
                    spellCheck="false"
                    onChange={(event) => set("ai.base_url", event.target.value)}
                  />
                  <span className="hint">Por defecto corre en 127.0.0.1:11434.</span>
                </label>

                {aiRunning && !aiCloud && !aiStatus.model_present && (
                  <div className="ai-warning">
                    El modelo <code>{ai.model || aiStatus.model}</code> no está descargado.
                    {aiPull.running
                      ? " La descarga está en curso."
                      : " Descargalo una vez y queda disponible offline."}
                  </div>
                )}

                {(aiPull.running || aiPull.status === "error" || aiPull.status === "listo") && (
                  <div className="field">
                    <span className="field__label">
                      Descarga del modelo {aiPull.running ? `${aiPull.percent || 0}%` : ""}
                    </span>
                    {aiPull.running && (
                      <div className="ai-progress">
                        <i style={{ width: `${Math.max(2, aiPull.percent || 0)}%` }} />
                      </div>
                    )}
                    <span className="hint">
                      {aiPull.error
                        ? `Error: ${aiPull.error}`
                        : aiPull.running
                          ? `${aiPull.status || "descargando"} · ${formatBytes(aiPull.completed)} / ${formatBytes(aiPull.total)}`
                          : aiPull.status === "listo"
                            ? "Modelo descargado ✓"
                            : ""}
                    </span>
                  </div>
                )}

                <div className="actions">
                  <button className="btn btn--primary btn--sm" onClick={pullAiModel} disabled={Boolean(aiPull.running)}>
                    Descargar modelo
                  </button>
                  <button className="btn btn--ghost btn--sm" onClick={() => loadAiStatus(ai.base_url)} disabled={aiLoading}>
                    {aiLoading ? "Consultando…" : "Reintentar conexión"}
                  </button>
                  <button className="btn btn--ghost btn--sm" onClick={openOllamaInstall}>
                    Descargar / reinstalar
                  </button>
                </div>
                {aiError && <p className="hint">{aiError}</p>}
              </div>
            </div>
          </div>
        )}

        {providerModal === "groq" && (
          <div className="modal" onClick={() => setProviderModal("")}>
            <div className="modal__panel" onClick={(event) => event.stopPropagation()}>
              <div className="modal__head">
                <div>
                  <h2>Groq · API keys</h2>
                  <p className="hint">
                    Groq responde por internet y no gasta CPU. Podés guardar varias keys con un
                    nombre: cada pedido usa la siguiente. Si una key falla, se prueba con las demás.
                  </p>
                </div>
                <span className={`pill pill--sm pill--${groq?.configured ? "ok" : "idle"}`}>
                  <i className={`dot dot--${groq?.configured ? "ok" : "idle"}`} />
                  {groq ? `${groq.keys?.length || 0} key(s)` : "Consultando…"}
                </span>
              </div>

              <div className="modal__body">
                {(groq?.keys || []).length === 0 && (
                  <div className="ai-warning">
                    Todavía no hay keys. Las keys de Groq se piden en console.groq.com/keys.
                  </div>
                )}

                <div className="map">
                  {(groq?.keys || []).map((item) => (
                    <div className="map__row" key={item.name}>
                      <strong style={{ minWidth: 120 }}>{item.name}</strong>
                      <span className="hint hint--mono">{item.masked}</span>
                      <button
                        className="btn btn--ghost btn--sm"
                        onClick={() => removeGroqKey(item.name)}
                        disabled={groqBusy}
                      >
                        Quitar
                      </button>
                    </div>
                  ))}
                </div>

                <div className="story-draft__row">
                  <label className="field">
                    <span className="field__label">Nombre</span>
                    <input
                      className="input"
                      value={groqName}
                      placeholder="Cuenta principal"
                      onChange={(event) => setGroqName(event.target.value)}
                    />
                  </label>
                  <label className="field">
                    <span className="field__label">API key</span>
                    <input
                      className="input"
                      type="password"
                      value={groqKey}
                      placeholder="gsk_…"
                      spellCheck="false"
                      autoComplete="off"
                      onChange={(event) => setGroqKey(event.target.value)}
                    />
                  </label>
                </div>

                <div className="actions">
                  <button className="btn btn--primary btn--sm" onClick={addGroqKey} disabled={groqBusy}>
                    {groqBusy ? "Guardando…" : "Agregar key"}
                  </button>
                  <button
                    className="btn btn--secondary btn--sm"
                    onClick={testGroq}
                    disabled={groqBusy || !(groq?.models || []).length}
                  >
                    Probar respuesta
                  </button>
                  <button className="btn btn--ghost btn--sm" onClick={() => setProviderModal("")}>
                    Cerrar
                  </button>
                </div>

                {groqMsg && <p className="hint">{groqMsg}</p>}
                {groqTest && (
                  <div className="ai-result">
                    <span>Respuesta generada</span>
                    {groqTest}
                  </div>
                )}
                <p className="hint">
                  Modelos disponibles: {(groq?.models || []).slice(0, 6).join(", ") || "—"}. Las
                  keys quedan solo en el motor y nunca se muestran completas.
                </p>
              </div>
            </div>
          </div>
        )}

        {providerModal === "gemini" && (
          <div className="modal" onClick={() => setProviderModal("")}>
            <div className="modal__panel" onClick={(event) => event.stopPropagation()}>
              <div className="modal__head">
                <div>
                  <h2>Gemini · API keys</h2>
                  <p className="hint">
                    Gemini responde por internet con la API de Google. Podés guardar varias keys con
                    un nombre: cada pedido usa la siguiente. Si una key falla, se prueba con las
                    demás.
                  </p>
                </div>
                <span className={`pill pill--sm pill--${gemini?.configured ? "ok" : "idle"}`}>
                  <i className={`dot dot--${gemini?.configured ? "ok" : "idle"}`} />
                  {gemini ? `${gemini.keys?.length || 0} key(s)` : "Consultando…"}
                </span>
              </div>

              <div className="modal__body">
                {(gemini?.keys || []).length === 0 && (
                  <div className="ai-warning">
                    Todavía no hay keys. Las keys de Gemini se piden en aistudio.google.com/apikey.
                  </div>
                )}

                <div className="map">
                  {(gemini?.keys || []).map((item) => (
                    <div className="map__row" key={item.name}>
                      <strong style={{ minWidth: 120 }}>{item.name}</strong>
                      <span className="hint hint--mono">{item.masked}</span>
                      <button
                        className="btn btn--ghost btn--sm"
                        onClick={() => removeGeminiKey(item.name)}
                        disabled={geminiBusy}
                      >
                        Quitar
                      </button>
                    </div>
                  ))}
                </div>

                <div className="story-draft__row">
                  <label className="field">
                    <span className="field__label">Nombre</span>
                    <input
                      className="input"
                      value={geminiName}
                      placeholder="Cuenta principal"
                      onChange={(event) => setGeminiName(event.target.value)}
                    />
                  </label>
                  <label className="field">
                    <span className="field__label">API key</span>
                    <input
                      className="input"
                      type="password"
                      value={geminiKey}
                      placeholder="AIza…"
                      spellCheck="false"
                      autoComplete="off"
                      onChange={(event) => setGeminiKey(event.target.value)}
                    />
                  </label>
                </div>

                <div className="actions">
                  <button className="btn btn--primary btn--sm" onClick={addGeminiKey} disabled={geminiBusy}>
                    {geminiBusy ? "Guardando…" : "Agregar key"}
                  </button>
                  <button
                    className="btn btn--secondary btn--sm"
                    onClick={testGemini}
                    disabled={geminiBusy || !(gemini?.models || []).length}
                  >
                    Probar respuesta
                  </button>
                  <button className="btn btn--ghost btn--sm" onClick={() => setProviderModal("")}>
                    Cerrar
                  </button>
                </div>

                {geminiMsg && <p className="hint">{geminiMsg}</p>}
                {geminiTest && (
                  <div className="ai-result">
                    <span>Respuesta generada</span>
                    {geminiTest}
                  </div>
                )}
                <p className="hint">
                  Modelos disponibles: {(gemini?.models || []).slice(0, 6).join(", ") || "—"}. Las
                  keys quedan solo en el motor y nunca se muestran completas.
                </p>
              </div>
            </div>
          </div>
        )}
        </>
      )}

      {section === "voz" && (
        <section className="card settings-card">
          <div className="card__head">
            <div>
              <h2>Voz del co-host</h2>
              <p className="hint">
                Convierte la respuesta de la IA en audio local. Los dos motores corren en CPU,
                sin nube y sin GPU; el modelo se descarga una vez y queda offline.
              </p>
            </div>
            <span className={`pill pill--sm pill--${ttsTone}`}>
              <i className={`dot dot--${ttsTone}`} />
              {!ttsStatus
                ? "Consultando…"
                : !ttsStatus.runtime
                  ? "Falta sherpa-onnx"
                  : ttsEngine.ready
                    ? "Modelo listo"
                    : "Falta el modelo"}
            </span>
          </div>

          {ttsStatus && !ttsStatus.runtime && (
            <div className="ai-warning ai-warning--bad">
              Esta instalación del motor no trae <code>sherpa-onnx</code>. Reinstalá la app
              desde el release más reciente para habilitar la voz.
            </div>
          )}

          <label className="field">
            <span className="field__label">Motor de voz</span>
            <select
              className="input"
              value={tts.engine || "kokoro"}
              onChange={(event) => {
                const next = event.target.value;
                set("tts.engine", next);
                set("tts.voice", next === "supertonic" ? "F1" : "ef_dora");
              }}
            >
              <option value="kokoro">Kokoro-82M · cálida y liviana (Apache 2.0)</option>
              <option value="supertonic">Supertonic 3 · rápida y 31 idiomas (OpenRAIL-M)</option>
            </select>
            <span className="hint">
              {tts.engine === "supertonic"
                ? "Supertonic 3 pesa 99M parámetros y habla 31 idiomas en CPU."
                : "Kokoro-82M suena más natural en español y gasta menos CPU por frase."}
            </span>
          </label>

          <div className="field">
            <span className="field__label">Modelo</span>
            <span className="hint">
              {ttsEngine.ready
                ? `Descargado · ${ttsEngine.label} (${formatBytes(ttsEngine.size)})`
                : `Falta ${ttsEngine.label || "el modelo"} (${formatBytes(
                    ttsEngine.size
                  )})`}
              {ttsDownload.running
                ? ` · ${ttsDownload.percent || 0}% de ${formatBytes(ttsDownload.total)}`
                : ttsDownload.status === "listo"
                  ? " · listo ✓"
                  : ttsDownload.error
                    ? ` · error: ${ttsDownload.error}`
                    : ""}
            </span>
            {ttsDownload.running && (
              <div className="ai-progress">
                <i style={{ width: `${Math.max(2, ttsDownload.percent || 0)}%` }} />
              </div>
            )}
            {!ttsEngine.ready && !ttsDownload.running && (
              <div className="actions">
                <button
                  className="btn btn--secondary btn--sm"
                  onClick={downloadTtsModel}
                  disabled={!ttsStatus?.runtime}
                >
                  Descargar modelo
                </button>
              </div>
            )}
          </div>

          <label className="field">
            <span className="field__label">Voz</span>
            <select
              className="input"
              value={tts.voice || "ef_dora"}
              onChange={(event) => set("tts.voice", event.target.value)}
            >
              {(ttsEngine.voices || []).map((voice) => (
                <option key={voice} value={voice}>
                  {voiceLabel(voice)}
                </option>
              ))}
            </select>
          </label>

          {tts.engine === "supertonic" && (
            <label className="field">
              <span className="field__label">Idioma de lectura</span>
              <select
                className="input"
                value={tts.lang || "es"}
                onChange={(event) => set("tts.lang", event.target.value)}
              >
                {TTS_LANGS.map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          )}

          <label className="field">
            <span className="field__label">
              Velocidad <span className="range-value">{(tts.speed ?? 1).toFixed(2)}x</span>
            </span>
            <input
              className="range"
              type="range"
              min="0.6"
              max="1.6"
              step="0.05"
              value={tts.speed ?? 1}
              onChange={(event) => set("tts.speed", Number(event.target.value))}
            />
          </label>

          <label className="field">
            <span className="field__label">
              Volumen de la voz <Percent value={tts.volume ?? 0.9} />
            </span>
            <input
              className="range"
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={tts.volume ?? 0.9}
              onChange={(event) => set("tts.volume", Number(event.target.value))}
            />
          </label>

          <label className="check-row">
            <input
              type="checkbox"
              checked={Boolean(tts.enabled)}
              onChange={(event) => set("tts.enabled", event.target.checked)}
            />
            <span>Leer en voz alta las respuestas de la IA</span>
          </label>

          <div className="actions">
            <button className="btn btn--primary" onClick={() => onSave()} disabled={busy}>
              Guardar ajustes
            </button>
            <button
              className="btn btn--secondary"
              onClick={testTts}
              disabled={ttsTesting || !ttsReady}
            >
              {ttsTesting ? "Generando…" : "Probar voz"}
            </button>
            <button className="btn btn--ghost" onClick={loadTtsStatus} disabled={ttsLoading}>
              {ttsLoading ? "Consultando…" : "Reintentar"}
            </button>
          </div>

          {ttsMsg && <p className="hint">{ttsMsg}</p>}
          <p className="hint">
            El audio se reproduce en la ventana de stream y en el navegador del panel. La
            primera vez el navegador puede pedir un clic en el overlay para habilitar sonido.
          </p>
        </section>
      )}

      {section === "general" && (
        <section className="card settings-card">
          <div className="card__head">
            <div>
              <h2>General</h2>
              <p className="hint">Overlay por defecto, motor local y actualizaciones.</p>
            </div>
          </div>

          <label className="field">
            <span className="field__label">Juego / overlay por defecto</span>
            <select className="input" value={game} onChange={(event) => setGame(event.target.value)}>
              {gameOptions.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>

          <div className="kv">
            <span>Motor local</span>
            <code>127.0.0.1:{enginePort}</code>
          </div>
          <div className="kv">
            <span>Estado</span>
            <span className={`pill pill--sm ${engine === "ok" ? "pill--ok" : "pill--bad"}`}>
              {engine === "ok" ? "activo" : "sin conexión"}
            </span>
          </div>

          <div className="actions actions--end">
            {updateState === "checking" && <span className="hint">Buscando…</span>}
            {updateState === "available" && updateInfo && (
              <span className="hint">Nueva versión v{updateInfo.version}</span>
            )}
            {updateState === "downloading" && (
              <span className="hint">Descargando… {updateProgress}%</span>
            )}
            {updateState === "available" ? (
              <button className="btn btn--primary btn--sm" onClick={installUpdate}>
                Actualizar ahora
              </button>
            ) : (
              <button
                className="btn btn--ghost btn--sm"
                onClick={() => onCheckUpdates(true)}
                disabled={updateState === "checking" || updateState === "downloading"}
              >
                Buscar actualizaciones
              </button>
            )}
          </div>
        </section>
      )}
    </main>
  );
}
