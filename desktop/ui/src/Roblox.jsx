import React, { useEffect, useState } from "react";

// Tab Roblox: vista principal de proyectos + salud del sistema, modal "Nuevo video"
// y modal de proyecto de 3 pestañas (Idea y Config · Guion y Beats · Validación y Render)
// con progreso por etapa, paso exacto y cronómetro en vivo.
const EMPTY_FORM = {
  idea: "",
  mode: "short",
  template: "regla",
  seconds: 45,
  elements: "",
  protagonist: "",
  friend: "",
  loved_one: "",
  villain: "",
  music_asset_id: "",
  voice: "es-MX-DaliaNeural",
  model: "",
  director_model: "",
};

const TAB_LABELS = [
  { id: "idea", title: "1. Idea y Config" },
  { id: "guion", title: "2. Guion y Beats" },
  { id: "render", title: "3. Validación y Render" },
];

function shortDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("es-AR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatElapsed(stage, nowSec) {
  if (!stage) return "";
  let sec = Number(stage.elapsed_s || 0);
  if (stage.status === "running" && stage.started_at) {
    sec = Math.max(sec, nowSec - Number(stage.started_at));
  }
  if (!sec || sec < 0) return stage.status === "running" ? "00:00" : "";
  const whole = Math.floor(sec);
  const mins = Math.floor(whole / 60);
  const rem = whole % 60;
  if (mins > 0) {
    return `${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
  }
  return `${sec.toFixed(stage.status === "running" ? 0 : 1)}s`;
}

function stageDotClass(stage) {
  if (!stage) return "dot--idle";
  if (stage.status === "running") return "dot--pending";
  if (stage.status === "done") return "dot--ok";
  if (stage.status === "error") return "dot--bad";
  return "dot--idle";
}

function stageStatusText(stage) {
  if (!stage || stage.status === "idle") return "Pendiente";
  if (stage.status === "running") return "En ejecución";
  if (stage.status === "done") return "Completado";
  if (stage.status === "error") return "Error";
  return stage.status;
}

function StageProgress({ title, stage, nowSec, compact = false }) {
  const s = stage || { status: "idle", step: "", detail: "Sin iniciar", percent: 0, elapsed_s: 0 };
  const elapsed = formatElapsed(s, nowSec);
  const pct = Math.max(0, Math.min(100, Number(s.percent || 0)));
  const boxCls = [
    "roblox-stage-box",
    s.status === "running" ? "roblox-stage-box--running" : "",
    s.status === "error" ? "roblox-stage-box--error" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={boxCls}>
      <div className="roblox-stage-box__head">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <i className={`dot ${stageDotClass(s)}`} />
          <strong>{title}</strong>
          {s.step && <span className="tag">{s.step}</span>}
        </span>
        <span className="hint" style={{ display: "inline-flex", gap: 10, alignItems: "center" }}>
          <span>{stageStatusText(s)}</span>
          {elapsed && <strong>{elapsed}</strong>}
          <span>{pct}%</span>
        </span>
      </div>
      <div className="story-progress">
        <div className="story-progress__bar">
          <i style={{ width: `${pct}%` }} />
        </div>
        {!compact && (
          <div className="story-progress__meta">
            <span>{s.detail || "Sin actividad"}</span>
          </div>
        )}
      </div>
      {compact && s.detail && (
        <p className="hint" style={{ margin: "5px 0 0", fontSize: 12 }}>
          {s.detail}
        </p>
      )}
      {s.error && (
        <p className="error" style={{ marginTop: 6 }}>
          {s.error}
        </p>
      )}
    </div>
  );
}

function VoiceNotice({ voice, status, download, onDownload }) {
  if (!String(voice || "").toLowerCase().startsWith("sc-")) return null;
  const dl = download || {};
  if (status?.supertonic_ready !== false && !dl.running) return null;
  const mb = Math.round((dl.bytes || 0) / (1024 * 1024));
  return (
    <div className="hint" style={{ marginTop: 4 }}>
      <p>La voz Supertonic es local. La primera vez baja el modelo (~400 MB) y necesita internet una vez.</p>
      {dl.running ? (
        <p>Bajando el modelo… {dl.percent || 0} % · {mb} MB de ~400 MB</p>
      ) : (
        <button type="button" className="btn btn--secondary btn--sm" onClick={() => onDownload && onDownload()}>
          Bajar modelo ahora
        </button>
      )}
      {dl.error ? <p className="error">{dl.error}</p> : null}
    </div>
  );
}

function ConfigFields({ values, onChange, onModeChange, status, download, onDownload }) {
  const characters = status?.characters || [];
  const musicList = status?.music || [];
  const voices = status?.voices || [];
  const models = status?.models || [];
  const modes = status?.modes || [
    { id: "short", label: "Short rápido (45-60 s)", default_seconds: 45 },
    { id: "full", label: "Historia completa (90-120 s)", default_seconds: 95 },
  ];
  const templates = status?.templates || [
    { id: "regla", label: "Regla absurda" },
    { id: "costumbre", label: "Costumbre macabra" },
    { id: "prohibicion", label: "Prohibición silenciosa" },
  ];

  return (
    <>
      <label className="field">
        <span className="field__label">Tu idea («En este pueblo todos…»)</span>
        <textarea
          className="input ai-textarea"
          value={values.idea || ""}
          placeholder="En este pueblo, si mirás el cielo tres segundos, algo te mira de vuelta."
          onChange={(event) => onChange("idea", event.target.value)}
        />
      </label>

      <div className="story-draft__row">
        <label className="field">
          <span className="field__label">Formato y duración</span>
          <select
            className="input"
            value={values.mode || "short"}
            onChange={(event) => onModeChange(event.target.value, modes)}
          >
            {modes.map((item) => (
              <option key={item.id} value={item.id}>{item.label}</option>
            ))}
          </select>
        </label>

        <label className="field">
          <span className="field__label">Segundos</span>
          <input
            className="input"
            type="number"
            min="15"
            max="150"
            step="5"
            value={values.seconds || 45}
            onChange={(event) => onChange("seconds", event.target.value)}
          />
          <span className="hint">≈ {Math.round((Number(values.seconds) || 45) * 4.3)} palabras.</span>
        </label>
      </div>

      <div className="story-draft__row">
        <label className="field">
          <span className="field__label">Plantilla</span>
          <select
            className="input"
            value={values.template || "regla"}
            onChange={(event) => onChange("template", event.target.value)}
          >
            {templates.map((item) => (
              <option key={item.id} value={item.id}>{item.label}</option>
            ))}
          </select>
        </label>

        <label className="field">
          <span className="field__label">Voz en español</span>
          <select
            className="input"
            value={values.voice || "es-MX-DaliaNeural"}
            onChange={(event) => onChange("voice", event.target.value)}
          >
            {voices.map((v) => (
              <option key={v.id} value={v.id}>{v.label}</option>
            ))}
          </select>
        </label>
      </div>

      <VoiceNotice voice={values.voice} status={status} download={download} onDownload={onDownload} />

      <div className="story-draft__row">
        <label className="field">
          <span className="field__label">Protagonista («yo»)</span>
          <select
            className="input"
            value={values.protagonist || ""}
            onChange={(event) => onChange("protagonist", event.target.value)}
          >
            <option value="">Automático (desde Assets)</option>
            {characters.map((c) => (
              <option key={c.engine_id} value={c.engine_id}>
                {c.name}{c.role ? ` · ${c.role}` : ""}
              </option>
            ))}
          </select>
        </label>

        <label className="field">
          <span className="field__label">Amigo / aliado</span>
          <select
            className="input"
            value={values.friend || ""}
            onChange={(event) => onChange("friend", event.target.value)}
          >
            <option value="">Automático</option>
            {characters.map((c) => (
              <option key={c.engine_id} value={c.engine_id}>{c.name}</option>
            ))}
          </select>
        </label>
      </div>

      {values.mode === "full" && (
        <div className="story-draft__row">
          <label className="field">
            <span className="field__label">Ser querido en peligro</span>
            <select
              className="input"
              value={values.loved_one || ""}
              onChange={(event) => onChange("loved_one", event.target.value)}
            >
              <option value="">Automático</option>
              {characters.map((c) => (
                <option key={c.engine_id} value={c.engine_id}>{c.name}</option>
              ))}
            </select>
          </label>

          <label className="field">
            <span className="field__label">Villano</span>
            <select
              className="input"
              value={values.villain || ""}
              onChange={(event) => onChange("villain", event.target.value)}
            >
              <option value="">Automático</option>
              {characters.map((c) => (
                <option key={c.engine_id} value={c.engine_id}>{c.name}</option>
              ))}
            </select>
          </label>
        </div>
      )}

      <label className="field">
        <span className="field__label">Elementos fijos (opcional)</span>
        <textarea
          className="input ai-textarea"
          value={values.elements || ""}
          placeholder="Ej: usar bici en el parque; todos usan sombrero; sirena a las 3."
          onChange={(event) => onChange("elements", event.target.value)}
        />
      </label>

      <div className="story-draft__row">
        <label className="field">
          <span className="field__label">Modelo Guionista (Ollama / Groq)</span>
          <select
            className="input"
            value={values.model || ""}
            onChange={(event) => onChange("model", event.target.value)}
          >
            {models.map((name) => (
              <option key={name} value={name}>{name}</option>
            ))}
            {values.model && !models.includes(values.model) && (
              <option value={values.model}>{values.model}</option>
            )}
          </select>
        </label>

        <label className="field">
          <span className="field__label">Modelo Director JSON (Ollama / Groq)</span>
          <select
            className="input"
            value={values.director_model || ""}
            onChange={(event) => onChange("director_model", event.target.value)}
          >
            <option value="">Mismo que guionista</option>
            {models.map((name) => (
              <option key={name} value={name}>{name}</option>
            ))}
          </select>
        </label>
      </div>

      <label className="field">
        <span className="field__label">Música de fondo (desde Assets)</span>
        <select
          className="input"
          value={values.music_asset_id || ""}
          onChange={(event) => onChange("music_asset_id", event.target.value)}
        >
          <option value="">Automática (base suave del motor)</option>
          {musicList.map((m) => (
            <option key={m.id} value={m.id}>{m.name}</option>
          ))}
        </select>
      </label>
    </>
  );
}

export default function Roblox({ enginePort, engine }) {
  const api = `http://127.0.0.1:${enginePort || 8799}`;
  const [status, setStatus] = useState(null);
  const [items, setItems] = useState([]);
  const [form, setForm] = useState(EMPTY_FORM);
  const [newModalOpen, setNewModalOpen] = useState(false);
  const [templateModal, setTemplateModal] = useState(false);
  const [templateForm, setTemplateForm] = useState({ label: "", brief: "" });
  const [templateMsg, setTemplateMsg] = useState("");
  const [templateBusy, setTemplateBusy] = useState(false);

  const [projectModalId, setProjectModalId] = useState(null);
  const [modalTab, setModalTab] = useState("idea");
  const [userPickedTab, setUserPickedTab] = useState(false);

  const [viewing, setViewing] = useState(null);
  const [draft, setDraft] = useState(null);
  const [modalMsg, setModalMsg] = useState("");
  const [newMsg, setNewMsg] = useState("");
  const [modelDl, setModelDl] = useState(null);

  const [startingPlan, setStartingPlan] = useState(false);
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const [rendering, setRendering] = useState(false);
  const [customVoice, setCustomVoice] = useState(null);
  const [zoomSheet, setZoomSheet] = useState("");
  const [nowSec, setNowSec] = useState(() => Date.now() / 1000);
  const [videoBust, setVideoBust] = useState(() => Date.now());

  const setNewField = (key, value) => setForm((prev) => ({ ...prev, [key]: value }));
  const setNewMode = (modeId, modes) => {
    const found = (modes || []).find((x) => x.id === modeId);
    setForm((prev) => ({
      ...prev,
      mode: modeId,
      seconds: found?.default_seconds || (modeId === "full" ? 95 : 45),
    }));
  };

  const editDraft = (key, value) => setDraft((prev) => ({ ...prev, [key]: value }));
  const editDraftMode = (modeId, modes) => {
    const found = (modes || []).find((x) => x.id === modeId);
    setDraft((prev) => ({
      ...prev,
      mode: modeId,
      seconds: found?.default_seconds || (modeId === "full" ? 95 : 45),
    }));
  };

  const readFile = (selected) =>
    new Promise((resolve, reject) => {
      if (!selected) {
        resolve("");
        return;
      }
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("No se pudo leer el archivo de voz."));
      reader.readAsDataURL(selected);
    });

  const loadStatus = async () => {
    try {
      const response = await fetch(`${api}/api/roblox/status`, { cache: "no-store" });
      const data = await response.json();
      setStatus(data);
      if (data.model) {
        setForm((prev) => ({ ...prev, model: prev.model || data.model }));
      }
      return data;
    } catch {
      setStatus(null);
      return null;
    }
  };

  const startSupertonicDownload = async () => {
    try {
      const response = await fetch(`${api}/api/roblox/supertonic/download`, { method: "POST" });
      const data = await response.json();
      setModelDl(data.ok ? data : { running: false, error: data.error || "No se pudo bajar el modelo." });
    } catch {
      setModelDl({ running: false, error: "No se pudo bajar el modelo." });
    }
  };

  // Poll the Supertonic model download while it runs.
  useEffect(() => {
    if (!modelDl || !modelDl.running) return undefined;
    const id = setInterval(async () => {
      try {
        const response = await fetch(`${api}/api/roblox/supertonic`, { cache: "no-store" });
        const data = await response.json();
        setModelDl(data);
        if (!data.running) await loadStatus();
      } catch {
        /* the next tick tries again */
      }
    }, 1000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modelDl && modelDl.running, api]);

  const loadItems = async () => {
    try {
      const response = await fetch(`${api}/api/roblox`, { cache: "no-store" });
      const data = await response.json();
      setItems(data.items || []);
    } catch {
      setItems([]);
    }
  };

  const saveTemplate = async () => {
    const label = templateForm.label.trim();
    const brief = templateForm.brief.trim();
    if (!label || !brief) {
      setTemplateMsg("Completá el nombre y la consigna.");
      return;
    }
    setTemplateBusy(true);
    setTemplateMsg("");
    try {
      const response = await fetch(`${api}/api/roblox/templates`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ label, brief }),
      });
      const data = await response.json();
      if (!data.ok) {
        setTemplateMsg(data.error || "No se pudo guardar la plantilla.");
        return;
      }
      setStatus((prev) => (prev ? { ...prev, templates: data.templates || prev.templates } : prev));
      setForm((prev) => ({ ...prev, template: data.template?.id || prev.template }));
      setTemplateForm({ label: "", brief: "" });
      setTemplateMsg(`Plantilla «${data.template?.label || label}» guardada.`);
    } catch {
      setTemplateMsg("El motor local no responde.");
    } finally {
      setTemplateBusy(false);
    }
  };

  const removeTemplate = async (id) => {
    setTemplateBusy(true);
    setTemplateMsg("");
    try {
      const response = await fetch(`${api}/api/roblox/templates/${encodeURIComponent(id)}`, {
        method: "DELETE",
      });
      const data = await response.json();
      if (!data.ok) {
        setTemplateMsg("Solo se pueden borrar las plantillas creadas por vos.");
        return;
      }
      setStatus((prev) => (prev ? { ...prev, templates: data.templates || prev.templates } : prev));
      setForm((prev) =>
        (data.templates || []).some((item) => item.id === prev.template)
          ? prev
          : { ...prev, template: "regla" }
      );
      setTemplateMsg("Plantilla borrada.");
    } catch {
      setTemplateMsg("El motor local no responde.");
    } finally {
      setTemplateBusy(false);
    }
  };

  const syncDraftFromVideo = (data, { preserveEdits = false } = {}) => {
    setViewing(data);
    setDraft((prev) => {
      if (preserveEdits && prev && prev.id === data.id && !data.active_job?.running) {
        return {
          ...prev,
          stages: data.stages,
          check: data.check,
          render: data.render,
          sheets: data.sheets,
          has_video: data.has_video,
          video_url: data.video_url,
          steps: data.steps?.length ? data.steps : prev.steps,
        };
      }
      return {
        id: data.id,
        idea: data.idea || "",
        elements: data.elements || "",
        title: data.title || "",
        town: data.town || "",
        rule: data.rule || "",
        loophole: data.loophole || "",
        mode: data.mode || "short",
        mode_label: data.mode_label || "",
        cast_map: data.cast_map || { yo: data.protagonist || "red" },
        protagonist: data.protagonist || "",
        friend: data.friend || "",
        loved_one: data.loved_one || "",
        villain: data.villain || "",
        place: data.place || "",
        hook: data.hook || "",
        development: data.development || [],
        twist: data.twist || "",
        beats: data.beats || [],
        template: data.template || "regla",
        seconds: data.seconds || 45,
        words: data.words || 0,
        target_words: data.target_words || 0,
        model: data.model || status?.model || "",
        director_model: data.director_model || "",
        music_asset_id: data.music_asset_id || "",
        voice: data.voice || "es-MX-DaliaNeural",
        steps: data.steps || [],
      };
    });
  };

  const openProjectModal = async (id, initialTab = null, { preserveEdits = false } = {}) => {
    if (!preserveEdits) setModalMsg("");
    try {
      const response = await fetch(`${api}/api/roblox/${encodeURIComponent(id)}`, {
        cache: "no-store",
      });
      if (!response.ok) throw new Error();
      const data = await response.json();
      syncDraftFromVideo(data, { preserveEdits });
      setProjectModalId(data.id);
      if (initialTab) {
        setModalTab(initialTab);
        setUserPickedTab(false);
      } else if (!preserveEdits) {
        // Default tab based on project state
        if (data.active_job?.tab) {
          setModalTab(data.active_job.tab);
        } else if (data.has_video || data.check) {
          setModalTab("render");
        } else if ((data.beats || []).length > 0) {
          setModalTab("guion");
        } else {
          setModalTab("idea");
        }
        setUserPickedTab(false);
      }
      return data;
    } catch {
      setModalMsg("No se pudo abrir el proyecto.");
      return null;
    }
  };

  useEffect(() => {
    loadStatus();
    loadItems();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api]);

  const running = Boolean(status?.running);
  const blenderInstalling = Boolean(status?.engine?.blender_install?.running);

  // Live 1s timer when any job or Blender download is running.
  useEffect(() => {
    if (!running && !blenderInstalling) return undefined;
    const t = setInterval(() => setNowSec(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, [running, blenderInstalling]);

  // Fast 1.5s polling during active work to stream exact step & progress.
  useEffect(() => {
    if (!running && !blenderInstalling) return undefined;
    const id = setInterval(async () => {
      const st = await loadStatus();
      loadItems();
      if (projectModalId) {
        await openProjectModal(projectModalId, null, { preserveEdits: true });
      }
      if (st?.running && !userPickedTab && projectModalId === st.video_id && st.tab) {
        setModalTab(st.tab);
      }
    }, 1500);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, blenderInstalling, projectModalId, userPickedTab, api]);

  // Completion transition hook.
  useEffect(() => {
    if (running) setRendering(true);
    if (!running && rendering) {
      setRendering(false);
      setVideoBust(Date.now());
      loadItems();
      if (projectModalId) {
        openProjectModal(projectModalId, null, { preserveEdits: false });
      }
      if (status?.step === "error" && status?.error) {
        setModalMsg(status.error);
      } else if (status?.label) {
        setModalMsg(status.label);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running, status?.step]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      if (zoomSheet) setZoomSheet("");
      else if (templateModal) setTemplateModal(false);
      else if (newModalOpen) setNewModalOpen(false);
      else if (projectModalId) setProjectModalId(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [zoomSheet, templateModal, newModalOpen, projectModalId]);

  const installBlender = async () => {
    try {
      const response = await fetch(`${api}/api/roblox/install-blender`, { method: "POST" });
      const data = await response.json();
      if (!data.ok) {
        setModalMsg(data.error || "No se pudo iniciar la descarga de Blender.");
        return;
      }
      loadStatus();
    } catch {
      setModalMsg("El motor local no responde.");
    }
  };

  const startPlan = async (payload, fromNewModal = true) => {
    if (fromNewModal) setNewMsg("");
    else setModalMsg("");
    if (!(payload.idea || "").trim()) {
      const err = "Escribí la idea del video.";
      if (fromNewModal) setNewMsg(err);
      else setModalMsg(err);
      return;
    }
    setStartingPlan(true);
    try {
      const response = await fetch(`${api}/api/roblox/start-plan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!data.ok) {
        const err = data.error || "No se pudo iniciar la generación.";
        if (fromNewModal) setNewMsg(err);
        else setModalMsg(err);
        return;
      }
      if (data.status) setStatus(data.status);
      if (fromNewModal) setNewModalOpen(false);
      loadItems();
      if (data.video) {
        syncDraftFromVideo(data.video);
        setProjectModalId(data.video.id);
        setModalTab("idea");
        setUserPickedTab(false);
        setModalMsg("Configuración inicial guardada. Arquitecto generando premisa…");
      }
    } catch {
      const err = "El motor local no responde.";
      if (fromNewModal) setNewMsg(err);
      else setModalMsg(err);
    } finally {
      setStartingPlan(false);
    }
  };

  const saveProjectEdits = async () => {
    if (!draft || !viewing?.id) return;
    setModalMsg("");
    setSaving(true);
    try {
      const response = await fetch(`${api}/api/roblox/create`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...draft, id: viewing.id }),
      });
      const data = await response.json();
      if (!data.ok) {
        setModalMsg(data.error || "No se pudo guardar el proyecto.");
        return;
      }
      if (data.video) syncDraftFromVideo(data.video);
      setModalMsg("Cambios guardados en disco.");
      loadItems();
    } catch {
      setModalMsg("El motor local no responde.");
    } finally {
      setSaving(false);
    }
  };

  const checkVideo = async (id) => {
    setChecking(true);
    setModalMsg("");
    try {
      const response = await fetch(`${api}/api/roblox/${encodeURIComponent(id)}/check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ auto_fix: true }),
      });
      const data = await response.json();
      if (!data.ok) {
        setModalMsg(data.error || "No se pudo validar el guion.");
        return;
      }
      if (data.video) syncDraftFromVideo(data.video);
      setModalMsg(
        data.problems_count === 0
          ? `Validación perfecta: 0 problemas (${data.fixed || 0} auto-ajustes).`
          : `Quedan ${data.problems_count} aviso(s) tras ${data.fixed || 0} auto-ajustes.`
      );
      loadItems();
    } catch {
      setModalMsg("El motor local no responde.");
    } finally {
      setChecking(false);
    }
  };

  const renderVideo = async (id, quality = "preview") => {
    setModalMsg("");
    setRendering(true);
    try {
      const customVoiceDataUrl = await readFile(customVoice);
      const response = await fetch(`${api}/api/roblox/${encodeURIComponent(id)}/render`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          quality,
          voice: draft?.voice || form.voice,
          music_asset_id: draft?.music_asset_id ?? form.music_asset_id,
          custom_voice_data_url: customVoiceDataUrl || "",
        }),
      });
      const data = await response.json();
      if (!data.ok) {
        setRendering(false);
        setModalMsg(data.error || "No se pudo iniciar el render.");
        return;
      }
      setModalMsg(
        quality === "final"
          ? "Render Final 1080×1920 iniciado. Podés cerrar y reabrir cuando quieras."
          : "Render Preview 540×960 iniciado. Podés cerrar y reabrir cuando quieras."
      );
      await loadStatus();
      loadItems();
      openProjectModal(id, "render", { preserveEdits: true });
    } catch (error) {
      setRendering(false);
      setModalMsg(error.message || "El motor local no responde.");
    }
  };

  const runPost = async (id) => {
    setModalMsg("");
    setRendering(true);
    try {
      const response = await fetch(`${api}/api/roblox/${encodeURIComponent(id)}/post`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          music_asset_id: draft?.music_asset_id ?? form.music_asset_id,
        }),
      });
      const data = await response.json();
      if (!data.ok) {
        setRendering(false);
        setModalMsg(data.error || "No se pudo actualizar el audio.");
        return;
      }
      setModalMsg("Re-mezclando música y subtítulos sin re-renderizar 3D…");
      loadStatus();
      loadItems();
    } catch {
      setRendering(false);
      setModalMsg("El motor local no responde.");
    }
  };

  const removeVideo = async (id) => {
    try {
      await fetch(`${api}/api/roblox/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (projectModalId === id) {
        setProjectModalId(null);
        setViewing(null);
        setDraft(null);
      }
      loadItems();
    } catch {
      setModalMsg("No se pudo borrar el proyecto.");
    }
  };

  const editBeat = (index, field, value) =>
    setDraft((prev) => {
      const nextBeats = (prev.beats || []).map((beat, at) =>
        at === index ? { ...beat, [field]: value } : beat
      );
      const hook = nextBeats[0]?.text || prev.hook;
      const twist = nextBeats.length > 1 ? nextBeats[nextBeats.length - 1]?.text : prev.twist;
      const development = nextBeats.slice(1, -1).map((b) => b.text);
      return { ...prev, beats: nextBeats, hook, development, twist };
    });

  const addBeat = () =>
    setDraft((prev) => ({
      ...prev,
      beats: [
        ...(prev.beats || []),
        {
          text: "",
          set: prev.place || "baseplate",
          place: { [Object.keys(prev.cast_map || { yo: "red" })[0]]: [-2, 0.5, 0] },
          do: [{ who: Object.keys(prev.cast_map || { yo: "red" })[0], do: "face", face: "worried", at: "w0" }],
          life: [2, 1],
        },
      ],
    }));

  const removeBeat = (index) =>
    setDraft((prev) => ({
      ...prev,
      beats: (prev.beats || []).filter((_, at) => at !== index),
    }));

  const draftWords = draft
    ? (draft.beats?.length
        ? draft.beats.map((b) => b.text)
        : [draft.hook, ...(draft.development || []), draft.twist]
      )
        .join(" ")
        .trim()
        .split(/\s+/)
        .filter(Boolean).length
    : 0;

  const videoSrc = viewing?.has_video
    ? `${api}/api/roblox/${encodeURIComponent(viewing.id)}/video?t=${videoBust}`
    : "";

  const engineInfo = status?.engine || {};
  const musicList = status?.music || [];
  const voices = status?.voices || [];
  const blenderJob = engineInfo.blender_install || {};
  const activeProject = running && status?.video_id ? items.find((i) => i.id === status.video_id) : null;
  const stages = viewing?.stages || {};
  const isThisProjectRunning = Boolean(running && viewing?.id && status?.video_id === viewing.id);

  return (
    <main className="grid">
      {/* Cabecera principal: estado del motor + botón principal + Nuevo video */}
      <section className="card col--wide">
        <div className="roblox-hero">
          <div>
            <h2 style={{ margin: 0 }}>Videos Roblox «En este pueblo…»</h2>
            <p className="hint" style={{ margin: "4px 0 10px" }}>
              Generá historias verticales con Ollama local o Groq y el motor 3D integrado.
            </p>
            <div className="roblox-health" style={{ marginBottom: 0 }}>
              <span className={`pill pill--sm ${engine === "ok" ? "pill--ok" : "pill--bad"}`}>
                <i className={`dot dot--${engine === "ok" ? "ok" : "bad"}`} />
                {engine === "ok" ? "Motor activo" : "Motor sin conexión"}
              </span>
              <span className={`pill pill--sm ${engineInfo.bundled ? "pill--ok" : "pill--bad"}`}>
                <i className={`dot dot--${engineInfo.bundled ? "ok" : "bad"}`} />
                Motor 3D {engineInfo.bundled ? "integrado" : "faltante"}
              </span>
              <span className={`pill pill--sm ${engineInfo.ffmpeg ? "pill--ok" : "pill--bad"}`}>
                <i className={`dot dot--${engineInfo.ffmpeg ? "ok" : "bad"}`} />
                FFmpeg {engineInfo.ffmpeg ? "listo" : "faltante"}
              </span>
              <span className={`pill pill--sm ${engineInfo.blender ? "pill--ok" : "pill--warn"}`}>
                <i className={`dot dot--${engineInfo.blender ? "ok" : "pending"}`} />
                Blender {engineInfo.blender ? "listo" : "no detectado"}
              </span>
              <span className={`pill pill--sm ${(status?.models || []).length > 0 ? "pill--ok" : "pill--bad"}`}>
                <i className={`dot dot--${(status?.models || []).length > 0 ? "ok" : "bad"}`} />
                Modelos {(status?.models || []).length > 0 ? `${status.models.length}` : "sin modelos"}
              </span>
            </div>
          </div>

          <div className="actions">
            <button
              className="btn btn--ghost"
              onClick={() => {
                setTemplateMsg("");
                setTemplateModal(true);
              }}
            >
              Plantillas
            </button>
            <button
              className="btn btn--primary btn--lg"
              onClick={() => {
                setNewMsg("");
                setNewModalOpen(true);
              }}
            >
              + Nuevo video
            </button>
          </div>
        </div>

        {!engineInfo.blender && (
          <div className="banner banner--warn" style={{ marginTop: 12 }}>
            <span>
              {blenderJob.running
                ? `${blenderJob.status} (${blenderJob.percent || 0}%)`
                : blenderJob.error
                  ? `Error al instalar Blender: ${blenderJob.error}`
                  : "Falta Blender 4.2+ para renderizar el video 3D."}
            </span>
            {!blenderJob.running && (
              <button className="btn btn--primary btn--sm" onClick={installBlender}>
                Instalar Blender portable
              </button>
            )}
          </div>
        )}

        {running && status?.video_id && (
          <div className="roblox-stage-box roblox-stage-box--running" style={{ marginTop: 12, marginBottom: 0 }}>
            <div className="roblox-stage-box__head">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <i className="dot dot--pending" />
                <strong>
                  En ejecución: {activeProject?.title || status.video_id}
                </strong>
                {status.step && <span className="tag">{status.step}</span>}
              </span>
              <div className="actions">
                <span className="hint">
                  <strong>
                    {formatElapsed({ status: "running", started_at: status.started, elapsed_s: status.elapsed_s }, nowSec)}
                  </strong>{" "}
                  · {status.percent || 0}%
                </span>
                <button
                  className="btn btn--secondary btn--sm"
                  onClick={() => openProjectModal(status.video_id, status.tab || null)}
                >
                  Abrir progreso
                </button>
              </div>
            </div>
            <div className="story-progress">
              <div className="story-progress__bar">
                <i style={{ width: `${status.percent || 0}%` }} />
              </div>
              <div className="story-progress__meta">
                <span>{status.detail || status.label || "Trabajando…"}</span>
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Lista de proyectos con vista previa, estado de video y progreso en vivo */}
      <section className="card col--wide">
        <div className="card__head">
          <div>
            <h2>Proyectos ({items.length})</h2>
            <p className="hint">Hacé clic en cualquier proyecto para abrir sus 3 etapas.</p>
          </div>
          <button className="btn btn--ghost btn--sm" onClick={loadItems}>
            Actualizar
          </button>
        </div>

        {items.length === 0 ? (
          <p className="hint">
            Todavía no hay proyectos. Tocá <strong>+ Nuevo video</strong> para crear tu primera historia.
          </p>
        ) : (
          <div className="roblox-projects">
            {items.map((item) => {
              const job = item.job;
              const isItemRunning = Boolean(job?.running);
              const badgeText = isItemRunning
                ? `En curso (${job.step || job.phase || "proceso"})`
                : item.has_video
                  ? item.quality === "final"
                    ? "Video Final"
                    : "Video Preview"
                  : "Solo guion";
              const badgeCls = isItemRunning
                ? "pill--warn"
                : item.has_video
                  ? "pill--ok"
                  : "pill--idle";

              return (
                <article
                  className="roblox-project"
                  key={item.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => openProjectModal(item.id)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      openProjectModal(item.id);
                    }
                  }}
                >
                  <div className="roblox-project__thumb">
                    {item.thumb_url ? (
                      <img src={`${api}${item.thumb_url}?t=${videoBust}`} alt={item.title} />
                    ) : (
                      <span className="roblox-project__empty">
                        {isItemRunning
                          ? "Generando proyecto…"
                          : item.has_video
                            ? "Video generado"
                            : "Sin preview todavía"}
                      </span>
                    )}
                    <span className={`pill pill--sm roblox-project__badge ${badgeCls}`}>
                      {badgeText}
                    </span>
                  </div>

                  <div className="roblox-project__meta">
                    <strong>{item.title}</strong>
                    {item.idea && (
                      <span className="hint" style={{ display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
                        {item.idea}
                      </span>
                    )}
                    <span className="hint">
                      {item.mode_label || item.template_label} · {item.seconds}s · {item.beats} beats · {shortDate(item.created_at)}
                    </span>
                  </div>

                  {isItemRunning && (
                    <StageProgress
                      title={job.tab === "render" ? "Validación y Render" : job.tab === "guion" ? "Guion y Beats" : "Idea y Config"}
                      stage={{
                        status: "running",
                        step: job.step,
                        detail: job.detail,
                        percent: job.percent,
                        started_at: job.started_at,
                        elapsed_s: job.elapsed_s,
                      }}
                      nowSec={nowSec}
                      compact
                    />
                  )}

                  <div className="actions" style={{ marginTop: "auto" }}>
                    <button
                      className="btn btn--secondary btn--sm"
                      onClick={(event) => {
                        event.stopPropagation();
                        openProjectModal(item.id);
                      }}
                    >
                      {isItemRunning ? "Ver progreso" : "Abrir"}
                    </button>
                    <button
                      className="btn btn--danger btn--sm"
                      onClick={(event) => {
                        event.stopPropagation();
                        removeVideo(item.id);
                      }}
                    >
                      Borrar
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>

      {/* Modal 1: Nuevo video */}
      {newModalOpen && (
        <div className="modal" onClick={() => setNewModalOpen(false)}>
          <div className="modal__panel" onClick={(e) => e.stopPropagation()}>
            <div className="modal__head">
              <div>
                <h2>Nuevo video «En este pueblo…»</h2>
                <p className="hint">
                  Al generar se guarda tu idea + configuración y pasás al proyecto en ejecución.
                </p>
              </div>
              <button className="btn btn--ghost btn--sm" onClick={() => setNewModalOpen(false)}>
                Cerrar
              </button>
            </div>
            <div className="modal__body">
              <ConfigFields
                values={form}
                onChange={setNewField}
                onModeChange={setNewMode}
                status={status}
                download={modelDl}
                onDownload={startSupertonicDownload}
              />
              {newMsg && <p className="error">{newMsg}</p>}
              <div className="actions actions--end">
                <button className="btn btn--ghost btn--sm" onClick={() => setNewModalOpen(false)}>
                  Cancelar
                </button>
                <button
                  className="btn btn--primary"
                  onClick={() => startPlan(form, true)}
                  disabled={startingPlan || running}
                >
                  {startingPlan
                    ? "Guardando e iniciando…"
                    : running
                      ? "Ya hay otro trabajo en ejecución"
                      : "Guardar y generar guion"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal de plantillas: crear y borrar consignas propias del pueblo */}
      {templateModal && (
        <div className="modal" onClick={() => setTemplateModal(false)}>
          <div className="modal__panel modal__panel--narrow" onClick={(e) => e.stopPropagation()}>
            <div className="modal__head">
              <div>
                <h2>Plantillas del Roblox</h2>
                <p className="hint">
                  La consigna guía al Arquitecto. Las plantillas propias se guardan en el motor y
                  aparecen en el selector de cada proyecto.
                </p>
              </div>
              <button className="btn btn--ghost btn--sm" onClick={() => setTemplateModal(false)}>
                Cerrar
              </button>
            </div>
            <div className="modal__body">
              {(status?.templates || []).map((item) => {
                const builtin = !item.custom;
                return (
                  <div className="map__row" key={item.id}>
                    <div style={{ flex: 1 }}>
                      <strong>{item.label}</strong>
                      <p className="hint" style={{ margin: "2px 0 0" }}>{item.brief}</p>
                    </div>
                    {builtin ? (
                      <span className="tag">incluida</span>
                    ) : (
                      <button
                        className="btn btn--danger btn--sm"
                        onClick={() => removeTemplate(item.id)}
                        disabled={templateBusy}
                      >
                        Borrar
                      </button>
                    )}
                  </div>
                );
              })}

              <label className="field">
                <span className="field__label">Nombre de la plantilla</span>
                <input
                  className="input"
                  value={templateForm.label}
                  placeholder="Ej: Regla del espejo"
                  onChange={(event) =>
                    setTemplateForm((prev) => ({ ...prev, label: event.target.value }))
                  }
                />
              </label>
              <label className="field">
                <span className="field__label">Consigna para el Arquitecto</span>
                <textarea
                  className="input ai-textarea"
                  value={templateForm.brief}
                  placeholder="Una regla nueva del pueblo, qué pasa si se rompe y cómo reaccionan los vecinos."
                  onChange={(event) =>
                    setTemplateForm((prev) => ({ ...prev, brief: event.target.value }))
                  }
                />
              </label>

              {templateMsg && <p className="hint">{templateMsg}</p>}
              <div className="actions actions--end">
                <button
                  className="btn btn--primary btn--sm"
                  onClick={saveTemplate}
                  disabled={templateBusy}
                >
                  {templateBusy ? "Guardando…" : "Crear plantilla"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal 2: Proyecto (3 pestañas: Idea y Config · Guion y Beats · Validación y Render) */}
      {projectModalId && viewing && (
        <div className="modal" onClick={() => setProjectModalId(null)}>
          <div className="modal__panel modal__panel--wide" onClick={(e) => e.stopPropagation()}>
            <div className="modal__head">
              <div>
                <h2>{viewing.title || "Proyecto Roblox"}</h2>
                <p className="hint">
                  {viewing.town ? `${viewing.town} · ` : ""}
                  {viewing.mode_label || viewing.mode} · {viewing.seconds || 45}s · {viewing.beats?.length || 0} beats
                  {viewing.has_video ? ` · Video (${viewing.render?.quality || "preview"})` : " · Sin video aún"}
                </p>
              </div>
              <div className="actions">
                {isThisProjectRunning && (
                  <span className="pill pill--sm pill--warn">
                    <i className="dot dot--pending" />
                    Ejecutando: {status?.step || "motor"} · {status?.percent || 0}%
                  </span>
                )}
                <button className="btn btn--ghost btn--sm" onClick={() => setProjectModalId(null)}>
                  Cerrar
                </button>
              </div>
            </div>

            <div className="roblox-tabs">
              {TAB_LABELS.map((t) => {
                const st = stages[t.id];
                const isTabRunning = st?.status === "running" || (isThisProjectRunning && status?.tab === t.id);
                return (
                  <button
                    key={t.id}
                    className={`roblox-tab ${modalTab === t.id ? "roblox-tab--active" : ""}`}
                    onClick={() => {
                      setModalTab(t.id);
                      setUserPickedTab(true);
                    }}
                  >
                    <i className={`dot ${stageDotClass(st)}`} />
                    <span>{t.title}</span>
                    {isTabRunning && st?.step && <span className="tag tag--accent">{st.step}</span>}
                  </button>
                );
              })}
            </div>

            <div className="modal__body">
              {/* Tab 1: Idea y Configuración */}
              {modalTab === "idea" && (
                <div>
                  <StageProgress
                    title="Etapa 1 · Idea, Config inicial y Arquitecto"
                    stage={stages.idea}
                    nowSec={nowSec}
                  />
                  {draft && (
                    <>
                      <ConfigFields
                        values={draft}
                        onChange={editDraft}
                        onModeChange={editDraftMode}
                        status={status}
                        download={modelDl}
                        onDownload={startSupertonicDownload}
                      />
                      <div className="actions actions--end">
                        {modalMsg && <span className="hint">{modalMsg}</span>}
                        <button
                          className="btn btn--ghost btn--sm"
                          onClick={saveProjectEdits}
                          disabled={saving || isThisProjectRunning}
                        >
                          {saving ? "Guardando…" : "Guardar configuración"}
                        </button>
                        <button
                          className="btn btn--primary btn--sm"
                          onClick={() => startPlan({ ...draft, id: viewing.id }, false)}
                          disabled={startingPlan || running}
                        >
                          {startingPlan ? "Iniciando…" : "Regenerar guion con esta config"}
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}

              {/* Tab 2: Guion y Beats */}
              {modalTab === "guion" && (
                <div>
                  <StageProgress
                    title="Etapa 2 · Guionista y Director de Beats"
                    stage={stages.guion}
                    nowSec={nowSec}
                  />

                  {viewing.steps?.length > 0 && (
                    <div className="story-steps" style={{ marginBottom: 12 }}>
                      {viewing.steps.map((st, idx) => (
                        <div className="story-steps__item" key={idx}>
                          <div className="story-steps__meta">
                            <span className="tag">{st.agent}</span>
                            <span className="hint">{st.model} · {(st.ms / 1000).toFixed(1)}s</span>
                          </div>
                          <span className="hint">{st.text}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  {isThisProjectRunning && (status?.log || []).length > 0 && (
                    <div className="story-log" style={{ marginBottom: 12 }}>
                      {(status.log || []).map((entry, idx) => (
                        <div className="story-log__item" key={idx}>
                          <span className="tag">{entry.agent}</span>
                          <span>{entry.text}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  {draft && (
                    <>
                      <div className="story-draft__row">
                        <label className="field">
                          <span className="field__label">Título</span>
                          <input
                            className="input"
                            value={draft.title}
                            onChange={(event) => editDraft("title", event.target.value)}
                          />
                        </label>
                        <label className="field">
                          <span className="field__label">Pueblo</span>
                          <input
                            className="input"
                            value={draft.town}
                            onChange={(event) => editDraft("town", event.target.value)}
                          />
                        </label>
                      </div>

                      {draft.loophole && (
                        <p className="hint" style={{ marginBottom: 10 }}>
                          <strong>Regla / Loophole:</strong> {draft.rule} → {draft.loophole}
                        </p>
                      )}

                      <div className="actions" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                        <span className="hint">
                          {draft.beats?.length || 0} beats · {draftWords} palabras
                          {draft.target_words ? ` (meta ${draft.target_words})` : ""} · cast:{" "}
                          {Object.entries(draft.cast_map || {}).map(([r, a]) => `${r}=${a}`).join(", ") || "pendiente"}
                        </span>
                        <button
                          className="btn btn--ghost btn--sm"
                          onClick={addBeat}
                          disabled={isThisProjectRunning}
                        >
                          + Agregar beat
                        </button>
                      </div>

                      {(draft.beats || []).length === 0 ? (
                        <p className="hint">
                          {stages.guion?.status === "running" || stages.idea?.status === "running"
                            ? "Los agentes están redactando y dirigiendo los beats…"
                            : "Todavía no hay beats generados."}
                        </p>
                      ) : (
                        <div className="roblox-beats">
                          {(draft.beats || []).map((beat, index) => (
                            <div className="roblox-beat" key={`beat-${index}`}>
                              <div className="roblox-beat__meta">
                                <strong>Beat {index + 1}</strong>
                                <div className="actions">
                                  <select
                                    className="input input--sm"
                                    value={beat.set || "baseplate"}
                                    onChange={(event) => editBeat(index, "set", event.target.value)}
                                  >
                                    {Object.entries(status?.sets || {}).map(([name]) => (
                                      <option key={name} value={name}>{name}</option>
                                    ))}
                                  </select>
                                  <button
                                    className="icon-btn"
                                    title="Quitar beat"
                                    onClick={() => removeBeat(index)}
                                    disabled={(draft.beats || []).length <= 1 || isThisProjectRunning}
                                  >
                                    ✕
                                  </button>
                                </div>
                              </div>
                              <input
                                className="input"
                                value={beat.text || ""}
                                onChange={(event) => editBeat(index, "text", event.target.value)}
                              />
                              <span className="hint">
                                Acciones: {(beat.do || []).map((a) => `${a.who}:${a.do}`).join(" · ") || "ninguna"}
                                {beat.props?.length ? ` · Props: ${beat.props.map((p) => p.prop).join(", ")}` : ""}
                                {beat.turkeys?.length ? ` · Criaturas: ${beat.turkeys.map((t) => t.style).join(", ")}` : ""}
                              </span>
                            </div>
                          ))}
                        </div>
                      )}

                      <div className="actions actions--end">
                        {modalMsg && <span className="hint">{modalMsg}</span>}
                        <button
                          className="btn btn--primary"
                          onClick={saveProjectEdits}
                          disabled={saving || isThisProjectRunning || !(draft.beats || []).length}
                        >
                          {saving ? "Guardando…" : "Guardar cambios del guion"}
                        </button>
                      </div>
                    </>
                  )}
                </div>
              )}

              {/* Tab 3: Validación y Render */}
              {modalTab === "render" && (
                <div>
                  <StageProgress
                    title="Etapa 3 · Validación (check), Voz y Render Blender"
                    stage={stages.render}
                    nowSec={nowSec}
                  />

                  {videoSrc ? (
                    <video className="roblox-video" src={videoSrc} controls playsInline />
                  ) : (
                    <p className="hint">
                      1. Validá el staging (<code>check</code>) · 2. Generá un Preview 540×960 rápido · 3. Revisá las hojas de contacto y lanzá el Render Final 1080×1920.
                    </p>
                  )}

                  <div className="story-draft__row" style={{ marginTop: 10 }}>
                    <label className="field">
                      <span className="field__label">Voz narrador</span>
                      <select
                        className="input input--sm"
                        value={draft?.voice || form.voice}
                        onChange={(event) => editDraft("voice", event.target.value)}
                      >
                        {voices.map((v) => (
                          <option key={v.id} value={v.id}>{v.label}</option>
                        ))}
                      </select>
                    </label>

                    <label className="field">
                      <span className="field__label">Música</span>
                      <select
                        className="input input--sm"
                        value={draft?.music_asset_id ?? form.music_asset_id}
                        onChange={(event) => editDraft("music_asset_id", event.target.value)}
                      >
                        <option value="">Automática</option>
                        {musicList.map((m) => (
                          <option key={m.id} value={m.id}>{m.name}</option>
                        ))}
                      </select>
                    </label>
                  </div>

                  <VoiceNotice
                    voice={draft?.voice || form.voice}
                    status={status}
                    download={modelDl}
                    onDownload={startSupertonicDownload}
                  />

                  <label className="field" style={{ marginTop: 6 }}>
                    <span className="field__label">O subir tu propia grabación de voz (.mp3 / .wav)</span>
                    <input
                      className="input input--sm"
                      type="file"
                      accept="audio/*"
                      onChange={(event) => setCustomVoice(event.target.files?.[0] || null)}
                    />
                  </label>

                  {viewing.check?.problems?.length > 0 && (
                    <div className="banner banner--warn" style={{ marginTop: 8, display: "block" }}>
                      <strong>Avisos de staging ({viewing.check.problems_count}):</strong>
                      <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>
                        {viewing.check.problems.slice(0, 6).map((p, i) => (
                          <li key={i}>{p}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {modalMsg && <p className="hint" style={{ marginTop: 8 }}>{modalMsg}</p>}

                  <div className="actions" style={{ marginTop: 10, flexWrap: "wrap" }}>
                    <button
                      className="btn btn--ghost btn--sm"
                      onClick={() => checkVideo(viewing.id)}
                      disabled={checking || running || !(viewing.beats || []).length}
                    >
                      {checking ? "Validando…" : "1. Validar y auto-corregir"}
                    </button>
                    <button
                      className="btn btn--secondary btn--sm"
                      onClick={() => renderVideo(viewing.id, "preview")}
                      disabled={rendering || running || !(viewing.beats || []).length}
                    >
                      {rendering || isThisProjectRunning ? "Renderizando…" : "2. Render Preview (540×960)"}
                    </button>
                    <button
                      className="btn btn--primary btn--sm"
                      onClick={() => renderVideo(viewing.id, "final")}
                      disabled={rendering || running || !(viewing.beats || []).length}
                    >
                      3. Render Final (1080×1920)
                    </button>
                    {videoSrc && (
                      <>
                        <button
                          className="btn btn--ghost btn--sm"
                          onClick={() => runPost(viewing.id)}
                          disabled={rendering || running}
                        >
                          Re-mezclar audio/música
                        </button>
                        <a className="btn btn--ghost btn--sm" href={videoSrc} download={`${viewing.id}.mp4`}>
                          Descargar .mp4
                        </a>
                      </>
                    )}
                  </div>

                  {viewing.sheets?.length > 0 && (
                    <div style={{ marginTop: 14 }}>
                      <span className="field__label">Hojas de contacto ({viewing.sheets.length})</span>
                      <div className="roblox-sheets">
                        {viewing.sheets.map((name) => {
                          const url = `${api}/api/roblox/${encodeURIComponent(viewing.id)}/sheet/${encodeURIComponent(name)}?t=${videoBust}`;
                          return (
                            <img
                              key={name}
                              src={url}
                              alt={name}
                              title="Clic para ampliar"
                              onClick={() => setZoomSheet(url)}
                            />
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Visor ampliado de hoja de contacto */}
      {zoomSheet && (
        <div className="modal" style={{ zIndex: 70 }} onClick={() => setZoomSheet("")}>
          <div className="modal__panel" onClick={(e) => e.stopPropagation()}>
            <div className="modal__head">
              <h2>Hoja de contacto</h2>
              <button className="btn btn--ghost btn--sm" onClick={() => setZoomSheet("")}>Cerrar</button>
            </div>
            <div className="modal__body">
              <img src={zoomSheet} alt="Hoja de contacto" style={{ width: "100%", borderRadius: 8 }} />
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
