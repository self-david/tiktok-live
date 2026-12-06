import React, { useState } from "react";
import { ANIMATION_OPTIONS, SOUND_OPTIONS, playSound } from "./sounds";

const SECTIONS = [
  { id: "conexion", label: "Conexión" },
  { id: "regalos", label: "Regalos" },
  { id: "animaciones", label: "Animaciones" },
  { id: "sonidos", label: "Sonidos" },
  { id: "audio", label: "Audio" },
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
              onChange={(event) => {
                const value = event.target.value;
                setSignKey(value);
                localStorage.setItem("signKey", value);
              }}
            />
            <span className="hint">
              Se guarda en este equipo y en el motor. Podés pegarla y cerrar la app: queda
              guardada.
            </span>
          </label>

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
