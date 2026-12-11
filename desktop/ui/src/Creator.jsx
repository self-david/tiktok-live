import React, { useEffect, useMemo, useRef, useState } from "react";

// Las historias sólo se leen con Supertonic: Kokoro queda fuera del creador.
const STORY_ENGINE = "supertonic";
const DEFAULT_PARTICIPANT = { name: "Narrador", voice: "F1", role: "narrador", gender: "femenino", personality: "", description: "" };
const FALLBACK_VOICES = {
  supertonic: ["F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5"],
};
// Mismo ritmo y mismo tope que usa el backend para pasar de minutos a escenas.
const WORDS_PER_MINUTE = 145;
// Una escena ronda los dos minutos, como en el backend.
const WORDS_PER_SCENE = 290;
const MAX_SCENES = 40;
const MAX_STORY_MINUTES = 40;
// Pasos del modal "Nueva historia", en el mismo estilo que Roblox.
const NEW_STEPS = [
  { id: "idea", title: "Idea y duración" },
  { id: "historia", title: "Historia" },
  { id: "voces", title: "Participantes" },
  { id: "generar", title: "Modelos y generar" },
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

function scenesFor(minutes) {
  const value = Math.min(MAX_STORY_MINUTES, Math.max(1, Number(minutes) || 3));
  return Math.max(1, Math.min(MAX_SCENES, Math.round((value * WORDS_PER_MINUTE) / WORDS_PER_SCENE)));
}

export default function Creator({ enginePort, engine }) {
  const api = `http://127.0.0.1:${enginePort || 8799}`;
  const [status, setStatus] = useState(null);
  const [items, setItems] = useState([]);
  const [voices, setVoices] = useState(FALLBACK_VOICES);
  const [form, setForm] = useState({
    idea: "",
    minutes: 3,
    title: "",
    description: "",
    elements: "",
    prompt: "",
    category: "terror",
    orchestrator: "",
    model: "",
  });
  const [participants, setParticipants] = useState([
    { ...DEFAULT_PARTICIPANT, id: 0 },
  ]);
  const [msg, setMsg] = useState("");
  const [newOpen, setNewOpen] = useState(false);
  const [step, setStep] = useState(0);
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [previewing, setPreviewing] = useState("");
  const [previewMsg, setPreviewMsg] = useState("");
  const [story, setStory] = useState(null);
  const [audioMsg, setAudioMsg] = useState("");
  const [planning, setPlanning] = useState(false);
  const [planMsg, setPlanMsg] = useState("");
  const [planSteps, setPlanSteps] = useState([]);
  const [catOpen, setCatOpen] = useState(false);
  const [catDraft, setCatDraft] = useState([]);
  const [catMsg, setCatMsg] = useState("");
  const [testsOpen, setTestsOpen] = useState(false);
  const [tests, setTests] = useState([]);
  const [testRuns, setTestRuns] = useState({});
  const [testBusy, setTestBusy] = useState("");
  const [testsMsg, setTestsMsg] = useState("");
  const nextId = useRef(1);
  const clipRef = useRef(null);

  useEffect(
    () => () => {
      if (clipRef.current) {
        clipRef.current.pause();
        clipRef.current.src = "";
        clipRef.current = null;
      }
    },
    []
  );

  const voiceOptions = useMemo(() => {
    const list = (voices && voices[STORY_ENGINE]) || [];
    const safe = list.length ? list : FALLBACK_VOICES[STORY_ENGINE];
    return safe.map((voice) => ({ value: voice, label: `Supertonic · ${voice}` }));
  }, [voices]);

  const loadStatus = async () => {
    try {
      const response = await fetch(`${api}/api/stories/status`, { cache: "no-store" });
      setStatus(await response.json());
    } catch {
      setStatus(null);
    }
  };

  const loadItems = async () => {
    try {
      const response = await fetch(`${api}/api/stories`, { cache: "no-store" });
      const data = await response.json();
      setItems(data.items || []);
    } catch {
      setItems([]);
    }
  };

  useEffect(() => {
    loadStatus();
    loadItems();
    fetch(`${api}/api/tts/status`, { cache: "no-store" })
      .then((response) => response.json())
      .then((data) => {
        const list = data?.engines?.[STORY_ENGINE]?.voices;
        if (Array.isArray(list) && list.length) setVoices({ [STORY_ENGINE]: list });
      })
      .catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api]);

  // Poll while a story is being written or its audio is being synthesized.
  const audioBusy = Boolean(status?.audio?.running);
  useEffect(() => {
    if (!status?.running && !audioBusy) return undefined;
    const id = setInterval(async () => {
      const wasRunning = status?.running;
      await loadStatus();
      if (wasRunning) loadItems();
    }, 2000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status?.running, audioBusy, api]);

  useEffect(() => {
    if (status && !status.running && status.percent === 100) loadItems();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status?.percent, status?.running]);

  // El motor propone el orquestador (Nemotron) y el redactor por defecto.
  useEffect(() => {
    if (!status) return;
    setForm((prev) => ({
      ...prev,
      orchestrator:
        prev.orchestrator || status.orchestrator || status.model || "",
      model: prev.model || status.writer || status.model || "",
    }));
  }, [status?.orchestrator, status?.writer, status?.model]);

  const set = (key, value) => setForm((prev) => ({ ...prev, [key]: value }));

  const voiceForGender = (gender, used) => {
    const female = voiceOptions.filter((option) => /^F/i.test(option.value));
    const male = voiceOptions.filter((option) => /^M/i.test(option.value));
    const pool = gender === "masculino" ? (male.length ? male : voiceOptions) : (female.length ? female : voiceOptions);
    const taken = new Set(used);
    const free = pool.find((option) => !taken.has(option.value));
    return (free || pool[0] || voiceOptions[0])?.value || "F1";
  };

  const addParticipant = () => {
    setParticipants((prev) => {
      const used = prev.map((item) => item.voice);
      const females = prev.filter((item) => (item.gender || "").startsWith("f")).length;
      const males = prev.filter((item) => (item.gender || "").startsWith("m")).length;
      const gender = females <= males ? "femenino" : "masculino";
      return [
        ...prev,
        {
          id: nextId.current++,
          name: `Personaje ${prev.length}`,
          voice: voiceForGender(gender, used),
          role: "personaje",
          gender,
          personality: "",
          description: "",
        },
      ];
    });
  };

  const editParticipant = (id, key, value) =>
    setParticipants((prev) => {
      const used = prev.filter((item) => item.id !== id).map((item) => item.voice);
      return prev.map((item) => {
        if (item.id !== id) return item;
        const next = { ...item, [key]: value };
        if (key === "gender") {
          next.voice = voiceForGender(value, used);
        }
        return next;
      });
    });

  const removeParticipant = (id) =>
    setParticipants((prev) => prev.filter((item) => item.id !== id));

  const previewVoice = async (voice) => {
    if (previewing) return;
    setPreviewing(voice);
    setPreviewMsg("");
    try {
      const response = await fetch(`${api}/api/tts/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tts: { engine: STORY_ENGINE, voice } }),
      });
      const data = await response.json();
      if (!data.ok) {
        setPreviewMsg(data.error || "No se pudo generar la voz.");
        return;
      }
      if (clipRef.current) {
        clipRef.current.pause();
        clipRef.current.src = "";
      }
      const clip = new Audio(`${api}${data.url}`);
      clipRef.current = clip;
      clip
        .play()
        .catch(() => setPreviewMsg("Se generó el audio pero el navegador bloqueó la reproducción."));
    } catch {
      setPreviewMsg("El motor local no responde.");
    } finally {
      setPreviewing("");
    }
  };

  // Paso previo: el orquestador rellena todo el panel desde una idea y minutos.
  const generateDraft = async () => {
    setPlanMsg("");
    setMsg("");
    if (!form.idea.trim()) {
      setPlanMsg("Escribí la idea de la historia.");
      return;
    }
    setPlanning(true);
    setPlanSteps([]);
    try {
      const response = await fetch(`${api}/api/stories/plan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          idea: form.idea,
          elements: form.elements,
          category: form.category,
          minutes: Number(form.minutes) || 3,
          orchestrator: form.orchestrator || status?.orchestrator || "",
        }),
      });
      const data = await response.json();
      if (!data.ok) {
        setPlanMsg(data.error || "No se pudo generar el borrador.");
        return;
      }
      setForm((prev) => ({
        ...prev,
        title: data.title || prev.title,
        description: data.description || prev.description,
        elements: data.elements || prev.elements,
        prompt: data.prompt || prev.prompt,
        category: data.category || prev.category,
      }));
      setParticipants(
        (data.participants || []).map((item) => ({ ...item, id: nextId.current++ }))
      );
      setPlanSteps(data.steps || []);
      setPlanMsg(
        `Borrador listo para ${data.minutes} min (~${data.target_words} palabras). ` +
          "Revisá y ajustá lo que quieras antes de generar."
      );
    } catch {
      setPlanMsg("El motor local no responde.");
    } finally {
      setPlanning(false);
    }
  };

  // Plantillas: cargan el brief completo y se pueden ejecutar sin escribir nada.
  const loadTemplate = (item) => {
    setForm((prev) => ({
      ...prev,
      idea: item.idea,
      title: "",
      description: item.description,
      elements: item.elements,
      prompt: item.prompt,
      category: item.category,
      minutes: item.minutes,
    }));
    setParticipants([{ ...DEFAULT_PARTICIPANT, id: nextId.current++ }]);
    setMsg("");
    setPlanMsg(
      `Plantilla «${item.label}» cargada. Revisala y generá el borrador o la historia.`
    );
  };

  const runTemplate = async (item) => {
    if (running) return;
    loadTemplate(item);
    const body = {
      idea: item.idea,
      title: "",
      description: item.description,
      elements: item.elements,
      prompt: item.prompt,
      category: item.category,
      minutes: item.minutes,
      scenes: scenesFor(item.minutes),
      orchestrator: form.orchestrator || status?.orchestrator || "",
      model: form.model || status?.writer || status?.model || "",
      participants: [
        {
          name: DEFAULT_PARTICIPANT.name,
          voice: DEFAULT_PARTICIPANT.voice,
          role: DEFAULT_PARTICIPANT.role,
          gender: DEFAULT_PARTICIPANT.gender,
          personality: "",
          description: "",
        },
      ],
    };
    try {
      const response = await fetch(`${api}/api/stories/create`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!data.ok) {
        setMsg(data.error || "No se pudo iniciar la historia.");
        return;
      }
      setStatus(data);
      setStory(null);
    } catch {
      setMsg("El motor local no responde.");
    }
  };

  const generate = async () => {
    setMsg("");
    if (
      !form.description.trim() &&
      !form.prompt.trim() &&
      !form.idea.trim() &&
      !form.elements.trim()
    ) {
      setMsg("Escribí una idea, una descripción, un prompt inicial o los elementos principales.");
      return;
    }
    if (!participants.length) {
      setMsg("Agregá al menos un participante con su voz.");
      return;
    }
    const body = {
      idea: form.idea,
      title: form.title,
      description: form.description,
      elements: form.elements,
      prompt: form.prompt,
      category: form.category,
      minutes: Number(form.minutes) || 3,
      scenes: scenesFor(Number(form.minutes) || 3),
      orchestrator: form.orchestrator || status?.orchestrator || "",
      model: form.model || status?.writer || status?.model || "",
      participants: participants.map(({ name, voice, role, personality, description, gender }) => ({
        name,
        voice,
        role,
        personality: personality || description || "",
        description: description || personality || "",
        gender: gender || "",
      })),
    };
    try {
      const response = await fetch(`${api}/api/stories/create`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!data.ok) {
        setMsg(data.error || "No se pudo iniciar la historia.");
        return;
      }
      setStatus(data);
      setStory(null);
    } catch {
      setMsg("El motor local no responde.");
    }
  };

  const startAudio = async () => {
    if (!story) return;
    setAudioMsg("");
    try {
      const response = await fetch(`${api}/api/stories/${encodeURIComponent(story.id)}/audio`, {
        method: "POST",
      });
      const data = await response.json();
      if (!data.ok) {
        setAudioMsg(data.error || "No se pudo generar el audio.");
        return;
      }
      setStatus((prev) => (prev ? { ...prev, audio: data.audio } : prev));
    } catch {
      setAudioMsg("El motor local no responde.");
    }
  };

  const openStory = async (id) => {
    setAudioMsg("");
    try {
      const response = await fetch(`${api}/api/stories/${encodeURIComponent(id)}`, {
        cache: "no-store",
      });
      if (!response.ok) throw new Error();
      setStory(await response.json());
    } catch {
      setMsg("No se pudo abrir la historia.");
    }
  };

  const removeStory = async (id) => {
    try {
      await fetch(`${api}/api/stories/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (story?.id === id) setStory(null);
      loadItems();
    } catch {
      setMsg("No se pudo borrar la historia.");
    }
  };

  // Cada test corre solo cuando se lo pide: el modal guarda el último resultado.
  const openTests = async () => {
    setTestsOpen(true);
    setTestsMsg("");
    try {
      const response = await fetch(`${api}/api/stories/tests`, { cache: "no-store" });
      const data = await response.json();
      setTests(data.tests || []);
      setTestRuns((prev) => {
        const next = { ...prev };
        for (const item of data.tests || []) {
          if (item.result) next[item.id] = item.result;
        }
        return next;
      });
    } catch {
      setTestsMsg("El motor local no responde.");
    }
  };

  const runOneTest = async (id) => {
    if (testBusy) return;
    setTestBusy(id);
    setTestsMsg("");
    try {
      const response = await fetch(`${api}/api/stories/tests/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id }),
      });
      const data = await response.json();
      if (!data.ok) {
        setTestsMsg(data.error || "No se pudo ejecutar la prueba.");
        return;
      }
      setTestRuns((prev) => ({ ...prev, [id]: data.result }));
    } catch {
      setTestsMsg("El motor local no responde.");
    } finally {
      setTestBusy("");
    }
  };

  // Escape cierra el modal de arriba, igual que en Roblox.
  useEffect(() => {
    const onKey = (event) => {
      if (event.key !== "Escape") return;
      if (story) setStory(null);
      else if (catOpen) setCatOpen(false);
      else if (testsOpen) setTestsOpen(false);
      else if (templatesOpen) setTemplatesOpen(false);
      else if (newOpen) setNewOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [story, catOpen, testsOpen, templatesOpen, newOpen]);

  const categories = status?.categories || [];
  const running = Boolean(status?.running);
  const log = status?.log || [];
  const audio = status?.audio;
  const storyAudio =
    story && audio && audio.story_id === story.id && audio.url ? audio : story?.audio;
  const audioRunning = Boolean(story && audio?.running && audio.story_id === story.id);
  const audioError = story && audio?.story_id === story.id ? audio?.error : "";

  const startCategories = () => {
    setCatDraft(categories.map((item) => ({ ...item })));
    setCatMsg("");
    setCatOpen(true);
  };

  const editCategory = (index, key, value) =>
    setCatDraft((prev) => prev.map((item, at) => (at === index ? { ...item, [key]: value } : item)));

  const removeCategory = (index) =>
    setCatDraft((prev) => prev.filter((_, at) => at !== index));

  const addCategory = () =>
    setCatDraft((prev) => [...prev, { id: "", label: "Nueva categoría", brief: "", prompt: "" }]);

  const saveCategories = async () => {
    try {
      const response = await fetch(`${api}/api/stories/categories`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ categories: catDraft }),
      });
      const data = await response.json();
      if (!data.ok) {
        setCatMsg(data.error || "No se pudieron guardar las categorías.");
        return;
      }
      const next = data.categories || [];
      setStatus((prev) => (prev ? { ...prev, categories: next } : prev));
      if (!next.some((item) => item.id === form.category)) {
        set("category", next[0]?.id || "");
      }
      setCatMsg("");
      setCatOpen(false);
    } catch {
      setCatMsg("El motor local no responde.");
    }
  };

  const storyCards = items.map((item) => ({ ...item, excerpt: item.preview || item.idea || "" }));

  return (
    <main className="grid">
      {/* Cabecera: estado del motor + botones principales */}
      <section className="card col--wide">
        <div className="roblox-hero">
          <div>
            <h2 style={{ margin: 0 }}>Historias del Creador</h2>
            <p className="hint" style={{ margin: "4px 0 10px" }}>
              El orquestador arma el borrador desde tu idea; después un modelo narrativo escribe
              la historia y la guarda como archivo JSON.
            </p>
            <div className="roblox-health" style={{ marginBottom: 0 }}>
              <span className={`pill pill--sm ${engine === "ok" ? "pill--ok" : "pill--bad"}`}>
                <i className={`dot dot--${engine === "ok" ? "ok" : "bad"}`} />
                {engine === "ok" ? "Motor activo" : "Motor sin conexión"}
              </span>
              <span className={`pill pill--sm ${(status?.models || []).length ? "pill--ok" : "pill--bad"}`}>
                <i className={`dot dot--${(status?.models || []).length ? "ok" : "bad"}`} />
                Modelos {(status?.models || []).length ? status.models.length : "sin modelos"}
              </span>
              <span className={`pill pill--sm ${voiceOptions.length ? "pill--ok" : "pill--warn"}`}>
                <i className={`dot dot--${voiceOptions.length ? "ok" : "pending"}`} />
                Voces {voiceOptions.length || "sin cargar"}
              </span>
              <span className={`pill pill--sm ${status?.audio?.running ? "pill--pending" : "pill--idle"}`}>
                <i className={`dot dot--${status?.audio?.running ? "pending" : "idle"}`} />
                Audio {status?.audio?.running ? "generando" : "listo"}
              </span>
            </div>
          </div>

          <div className="actions">
            <button
              className="btn btn--ghost"
              onClick={() => {
                setTemplatesOpen(true);
                setMsg("");
              }}
            >
              Plantillas
            </button>
            <button
              className="btn btn--primary btn--lg"
              onClick={() => {
                setMsg("");
                setPlanMsg("");
                setStep(0);
                setNewOpen(true);
              }}
            >
              + Nueva historia
            </button>
          </div>
        </div>

        {msg && (
          <p className="hint" style={{ marginTop: 10 }}>
            {msg}
          </p>
        )}
      </section>

      {/* Equipo de agentes: progreso visible sin abrir otro modal */}
      <section className="card col--wide story-agents">
        <div className="card__head">
          <div>
            <h2>Equipo de agentes</h2>
            <p className="hint">
              Arquitecto, guionista, crítico, validador y editor. El progreso se ve acá.
            </p>
          </div>
          <div className="actions">
            <button className="btn btn--ghost btn--sm" onClick={openTests}>
              Tests
            </button>
            <span
              className={`pill pill--sm ${
                running ? "pill--pending" : status?.step === "error" ? "pill--bad" : "pill--idle"
              }`}
            >
              <i className={`dot dot--${running ? "pending" : status?.step === "error" ? "bad" : "idle"}`} />
              {running
                ? `${status?.percent || 0}%`
                : status?.step === "error"
                  ? "Error"
                  : "En espera"}
            </span>
          </div>
        </div>

        <div className="story-progress">
          <div className="story-progress__bar">
            <i style={{ width: `${running ? status?.percent || 0 : status?.story_id ? 100 : 0}%` }} />
          </div>
          <div className="story-progress__meta">
            <span>
              <strong>{running ? status?.step || "agente" : status?.story_id ? "Terminado" : "Sin actividad"}</strong>
              {" · "}
              {running
                ? status?.label || "trabajando…"
                : status?.story_id
                  ? `Historia ${status.story_id}.json guardada`
                  : "Todavía no generaste ninguna historia."}
            </span>
            <span>
              {running ? `${status?.percent || 0}%` : ""}
              {status?.retries ? ` · ${status.retries} reintento(s)` : ""}
            </span>
          </div>
        </div>

        {status?.error && <div className="banner banner--bad">{status.error}</div>}
        {status?.story_id && !running && !status?.error && (
          <div className="banner banner--ok">
            Historia guardada como <code>{status.story_id}.json</code>.
            <button className="btn btn--ghost btn--sm" onClick={() => openStory(status.story_id)}>
              Ver
            </button>
          </div>
        )}

        <div className="story-log story-log--compact">
          {log.length === 0 && <p className="hint">Los pasos de cada agente aparecen acá.</p>}
          {log.slice(-4).map((entry, index) => (
            <div className="story-log__item" key={`${entry.at}-${index}`}>
              <span className="tag">{entry.agent}</span>
              <span>{entry.text}</span>
            </div>
          ))}
        </div>
      </section>

      {/* Historias guardadas en un grid de cards con preview */}
      <section className="card col--wide">
        <div className="card__head">
          <div>
            <h2>Historias ({items.length})</h2>
            <p className="hint">
              {items.length} archivo(s) JSON en disco. Abrí una card para ver cómo se generó.
            </p>
          </div>
          <button className="btn btn--ghost btn--sm" onClick={loadItems}>
            Actualizar
          </button>
        </div>

        {items.length === 0 ? (
          <p className="hint">
            Todavía no hay historias. Tocá <strong>+ Nueva historia</strong> para crear la primera.
          </p>
        ) : (
          <div className="roblox-projects">
            {storyCards.map((item) => (
              <article
                className="roblox-project story-card"
                key={item.id}
                role="button"
                tabIndex={0}
                onClick={() => openStory(item.id)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    openStory(item.id);
                  }
                }}
              >
                <div className="roblox-project__thumb story-card__thumb">
                  <span className="story-card__initial">
                    {(item.title || "?").trim().charAt(0).toUpperCase()}
                  </span>
                  <span className="pill pill--sm roblox-project__badge pill--idle">
                    {item.category_label || "Historia"}
                  </span>
                  {item.has_audio && (
                    <span className="pill pill--sm pill--ok story-card__audio">Audio listo</span>
                  )}
                </div>

                <div className="roblox-project__meta">
                  <strong>{item.title}</strong>
                  {item.excerpt && <p className="story-card__excerpt">{item.excerpt}</p>}
                  <span className="hint">
                    {item.scenes} escenas · {item.words} palabras
                    {item.minutes ? ` · ${item.minutes} min` : ""}
                  </span>
                  <span className="hint">{shortDate(item.created_at)}</span>
                </div>

                <div className="actions" style={{ marginTop: "auto" }}>
                  <button
                    className="btn btn--secondary btn--sm"
                    onClick={(event) => {
                      event.stopPropagation();
                      openStory(item.id);
                    }}
                  >
                    Abrir
                  </button>
                  <button
                    className="btn btn--danger btn--sm"
                    onClick={(event) => {
                      event.stopPropagation();
                      removeStory(item.id);
                    }}
                  >
                    Borrar
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* Modal: nueva historia en pasos */}
      {newOpen && (
        <div className="modal" onClick={() => setNewOpen(false)}>
          <div className="modal__panel modal__panel--wide" onClick={(e) => e.stopPropagation()}>
            <div className="modal__head">
              <div>
                <h2>Nueva historia</h2>
                <p className="hint">
                  Paso {step + 1} de {NEW_STEPS.length} · {NEW_STEPS[step].title}
                </p>
              </div>
              <button className="btn btn--ghost btn--sm" onClick={() => setNewOpen(false)}>
                Cerrar
              </button>
            </div>

            <div className="roblox-tabs">
              {NEW_STEPS.map((item, index) => (
                <button
                  key={item.id}
                  className={`roblox-tab ${step === index ? "roblox-tab--active" : ""}`}
                  onClick={() => setStep(index)}
                >
                  <i className={`dot ${index < step ? "dot--ok" : index === step ? "dot--pending" : "dot--idle"}`} />
                  <span>
                    {index + 1}. {item.title}
                  </span>
                </button>
              ))}
            </div>

            <div className="modal__body">
              {step === 0 && (
                <>
                  <label className="field">
                    <span className="field__label">Tu idea</span>
                    <textarea
                      className="input ai-textarea"
                      value={form.idea}
                      placeholder="Una chica empieza a escuchar sonidos detrás de su espejo."
                      onChange={(event) => set("idea", event.target.value)}
                    />
                    <span className="hint">
                      El orquestador completa título, descripción, prompt inicial, escenas y
                      participantes. La categoría queda como la elegiste.
                    </span>
                  </label>

                  <div className="story-draft__row">
                    <label className="field">
                      <span className="field__label">Categoría</span>
                      <div className="field__row">
                        <select
                          className="input"
                          value={form.category}
                          onChange={(event) => set("category", event.target.value)}
                        >
                          {(categories.length
                            ? categories
                            : [
                                { id: "terror", label: "Terror" },
                                { id: "reddit", label: "Historias de Reddit" },
                              ]
                          ).map((item) => (
                            <option key={item.id} value={item.id}>
                              {item.label}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          className="btn btn--ghost btn--sm"
                          onClick={startCategories}
                          title="Editar las categorías y sus consignas"
                        >
                          Categorías
                        </button>
                      </div>
                    </label>

                    <label className="field">
                      <span className="field__label">Duración (minutos)</span>
                      <input
                        className="input"
                        type="number"
                        min="1"
                        max={MAX_STORY_MINUTES}
                        step="1"
                        value={form.minutes}
                        onChange={(event) => set("minutes", event.target.value)}
                      />
                      <span className="hint">
                        ≈ {scenesFor(form.minutes)} escenas para {Number(form.minutes) || 1} min de
                        narración.
                      </span>
                    </label>
                  </div>

                  <div className="actions actions--end">
                    {planMsg && <span className="hint">{planMsg}</span>}
                    <button
                      className="btn btn--primary btn--sm"
                      onClick={generateDraft}
                      disabled={planning || running}
                    >
                      {planning ? "Planificando…" : "Generar borrador"}
                    </button>
                  </div>

                  {planSteps.length > 0 && (
                    <div className="story-log">
                      {planSteps.map((entry, index) => (
                        <div className="story-log__item" key={`plan-${index}`}>
                          <span className="tag">{entry.agent}</span>
                          <span>{entry.text}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}

              {step === 1 && (
                <>
                  <label className="field">
                    <span className="field__label">Título</span>
                    <input
                      className="input"
                      value={form.title}
                      placeholder="La casa de al lado"
                      onChange={(event) => set("title", event.target.value)}
                    />
                  </label>

                  <label className="field">
                    <span className="field__label">Descripción de la historia</span>
                    <textarea
                      className="input ai-textarea"
                      value={form.description}
                      placeholder="Un hombre vuelve al pueblo donde creció y descubre que nadie recuerda a su hermano."
                      onChange={(event) => set("description", event.target.value)}
                    />
                  </label>

                  <label className="field">
                    <span className="field__label">Prompt inicial</span>
                    <textarea
                      className="input ai-textarea"
                      value={form.prompt}
                      placeholder="Contala en primera persona, con un giro final que deje al oyente incómodo."
                      onChange={(event) => set("prompt", event.target.value)}
                    />
                  </label>

                  <label className="field">
                    <span className="field__label">Elementos principales</span>
                    <textarea
                      className="input ai-textarea"
                      value={form.elements}
                      placeholder="Todo ocurre en un bosque; el suceso principal fue a medianoche; el objeto clave es una linterna."
                      onChange={(event) => set("elements", event.target.value)}
                    />
                    <span className="hint">
                      Hechos base del mundo (escenario, hora, objeto clave). La duración genera{" "}
                      {scenesFor(form.minutes)} escenas.
                    </span>
                  </label>
                </>
              )}

              {step === 2 && (
                <>
                  <div className="card__head" style={{ padding: 0 }}>
                    <div>
                      <span className="field__label">Participantes</span>
                      <p className="hint">Las voces que leen la historia. El primero es el narrador.</p>
                    </div>
                    <button className="btn btn--ghost btn--sm" onClick={addParticipant}>
                      + Participante
                    </button>
                  </div>

                  {participants.map((item) => (
                    <div className="story-participant" key={item.id}>
                      <input
                        className="input"
                        value={item.name}
                        placeholder="Nombre"
                        onChange={(event) => editParticipant(item.id, "name", event.target.value)}
                      />
                      <select
                        className="input"
                        value={item.gender || ""}
                        onChange={(event) => editParticipant(item.id, "gender", event.target.value)}
                      >
                        <option value="femenino">Femenino</option>
                        <option value="masculino">Masculino</option>
                      </select>
                      <select
                        className="input"
                        value={item.voice}
                        onChange={(event) => editParticipant(item.id, "voice", event.target.value)}
                      >
                        {voiceOptions.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                      <select
                        className="input"
                        value={item.role}
                        onChange={(event) => editParticipant(item.id, "role", event.target.value)}
                      >
                        <option value="narrador">Narrador</option>
                        <option value="personaje">Personaje</option>
                      </select>
                      <input
                        className="input"
                        value={item.description || item.personality || ""}
                        placeholder="Descripción del personaje"
                        onChange={(event) => editParticipant(item.id, "description", event.target.value)}
                      />
                      <button
                        className="icon-btn"
                        title="Escuchar esta voz"
                        onClick={() => previewVoice(item.voice)}
                        disabled={Boolean(previewing)}
                      >
                        {previewing === item.voice ? "…" : "▶"}
                      </button>
                      <button
                        className="icon-btn"
                        title="Quitar"
                        onClick={() => removeParticipant(item.id)}
                        disabled={participants.length <= 1}
                      >
                        ✕
                      </button>
                    </div>
                  ))}

                  {previewMsg && <p className="hint">{previewMsg}</p>}
                </>
              )}

              {step === 3 && (
                <>
                  <div className="story-draft__row">
                    <label className="field">
                      <span className="field__label">Modelo orquestador</span>
                      <select
                        className="input"
                        value={form.orchestrator}
                        onChange={(event) => set("orchestrator", event.target.value)}
                      >
                        {(status?.models || []).map((name) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                        {form.orchestrator && !(status?.models || []).includes(form.orchestrator) && (
                          <option value={form.orchestrator}>{form.orchestrator}</option>
                        )}
                      </select>
                      <span className="hint">Planifica, revisa y coordina.</span>
                    </label>

                    <label className="field">
                      <span className="field__label">Modelo redactor</span>
                      <select
                        className="input"
                        value={form.model}
                        onChange={(event) => set("model", event.target.value)}
                      >
                        {(status?.models || []).map((name) => (
                          <option key={name} value={name}>
                            {name}
                          </option>
                        ))}
                        {form.model && !(status?.models || []).includes(form.model) && (
                          <option value={form.model}>{form.model}</option>
                        )}
                      </select>
                      <span className="hint">Escribe las escenas y las correcciones.</span>
                    </label>
                  </div>

                  <div className="story-info">
                    <div className="story-info__row">
                      <span>Categoría</span>
                      <span>
                        {(categories.find((item) => item.id === form.category) || {}).label ||
                          form.category}
                      </span>
                    </div>
                    <div className="story-info__row">
                      <span>Duración</span>
                      <span>
                        {Number(form.minutes) || 3} min · {scenesFor(form.minutes)} escenas
                      </span>
                    </div>
                    <div className="story-info__row">
                      <span>Participantes</span>
                      <span>{participants.length}</span>
                    </div>
                    <div className="story-info__row">
                      <span>Idea</span>
                      <span>{form.idea || "—"}</span>
                    </div>
                  </div>
                </>
              )}

              {msg && <p className="error">{msg}</p>}

              <div className="actions actions--end">
                <button
                  className="btn btn--ghost btn--sm"
                  onClick={() => setStep((prev) => Math.max(0, prev - 1))}
                  disabled={step === 0}
                >
                  Atrás
                </button>
                {step < NEW_STEPS.length - 1 ? (
                  <button
                    className="btn btn--primary btn--sm"
                    onClick={() => setStep((prev) => Math.min(NEW_STEPS.length - 1, prev + 1))}
                  >
                    Siguiente
                  </button>
                ) : (
                  <button className="btn btn--primary" onClick={generate} disabled={running}>
                    {running ? "Generando…" : "Generar historia"}
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal: plantillas de historias */}
      {templatesOpen && (
        <div className="modal" onClick={() => setTemplatesOpen(false)}>
          <div className="modal__panel modal__panel--narrow" onClick={(e) => e.stopPropagation()}>
            <div className="modal__head">
              <div>
                <h2>Plantillas de historias</h2>
                <p className="hint">
                  Historias completas para ejecutar y comparar. Cargá una para revisarla en el
                  formulario o generá la historia con los modelos elegidos.
                </p>
              </div>
              <button className="btn btn--ghost btn--sm" onClick={() => setTemplatesOpen(false)}>
                Cerrar
              </button>
            </div>

            <div className="modal__body">
              {(status?.templates || []).length === 0 && (
                <p className="hint">El motor todavía no devolvió plantillas.</p>
              )}
              {(status?.templates || []).map((item) => (
                <div className="map__row" key={item.id}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <strong>{item.label}</strong>
                    <p className="hint" style={{ margin: "2px 0 0" }}>
                      {item.category_label || item.category} · {item.minutes} min ·{" "}
                      {scenesFor(item.minutes)} escenas
                    </p>
                    <p className="hint" style={{ margin: "2px 0 0" }}>
                      {item.idea}
                    </p>
                  </div>
                  <div className="actions">
                    <button
                      className="btn btn--ghost btn--sm"
                      onClick={() => {
                        loadTemplate(item);
                        setStep(3);
                        setNewOpen(true);
                        setTemplatesOpen(false);
                      }}
                      disabled={running}
                    >
                      Cargar
                    </button>
                    <button
                      className="btn btn--primary btn--sm"
                      onClick={() => runTemplate(item)}
                      disabled={running}
                    >
                      Generar
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {catOpen && (
        <div
          className="modal"
          role="dialog"
          aria-modal="true"
          aria-label="Categorías"
          onClick={() => setCatOpen(false)}
        >
          <div
            className="modal__panel modal__panel--narrow"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="modal__head">
              <div>
                <h2>Categorías</h2>
                <p className="hint">
                  El nombre, la consigna y el system prompt que reciben los agentes en cada
                  categoría.
                </p>
              </div>
              <div className="actions">
                <button className="btn btn--ghost btn--sm" onClick={() => setCatOpen(false)}>
                  Cancelar
                </button>
                <button className="btn btn--primary btn--sm" onClick={saveCategories}>
                  Guardar
                </button>
              </div>
            </div>

            <div className="modal__body">
              {catDraft.map((item, index) => (
                <div className="story-category" key={index}>
                  <div className="story-category__head">
                    <input
                      className="input"
                      value={item.label}
                      placeholder="Nombre"
                      onChange={(event) => editCategory(index, "label", event.target.value)}
                    />
                    <input
                      className="input"
                      value={item.id}
                      placeholder="id"
                      title="Se usa en el archivo de la historia"
                      onChange={(event) => editCategory(index, "id", event.target.value)}
                    />
                    <button
                      className="icon-btn"
                      title="Quitar"
                      onClick={() => removeCategory(index)}
                    >
                      ✕
                    </button>
                  </div>
                  <label className="field">
                    <span className="field__label">Consigna</span>
                    <textarea
                      className="input ai-textarea"
                      value={item.brief}
                      onChange={(event) => editCategory(index, "brief", event.target.value)}
                    />
                  </label>
                  <label className="field">
                    <span className="field__label">System prompt</span>
                    <textarea
                      className="input ai-textarea"
                      value={item.prompt}
                      placeholder="Cómo tiene que contar el guionista esta categoría"
                      onChange={(event) => editCategory(index, "prompt", event.target.value)}
                    />
                  </label>
                </div>
              ))}
              <div className="actions actions--end">
                {catMsg && <span className="hint">{catMsg}</span>}
                <button className="btn btn--ghost btn--sm" onClick={addCategory}>
                  + Categoría
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {testsOpen && (
        <div
          className="modal"
          role="dialog"
          aria-modal="true"
          aria-label="Tests del creador"
          onClick={() => setTestsOpen(false)}
        >
          <div className="modal__panel" onClick={(event) => event.stopPropagation()}>
            <div className="modal__head">
              <div>
                <h2>Tests del creador</h2>
                <p className="hint">
                  Cada botón ejecuta una prueba y muestra el resultado, el tiempo, los modelos y
                  los prompts usados.
                </p>
              </div>
              <button className="btn btn--ghost btn--sm" onClick={() => setTestsOpen(false)}>
                Cerrar
              </button>
            </div>

            <div className="modal__body">
              {testsMsg && <div className="banner banner--bad">{testsMsg}</div>}
              {tests.length === 0 && <p className="hint">Cargando el catálogo…</p>}
              {tests.map((item) => {
                const run = testRuns[item.id];
                const busy = testBusy === item.id;
                return (
                  <div className="story-test" key={item.id}>
                    <div className="story-test__head">
                      <div>
                        <strong>{item.label}</strong>
                        <span className="hint">
                          {item.kind} ·{" "}
                          {item.models.length ? item.models.join(" + ") : "sin modelo"} · prompt{" "}
                          {item.prompt}
                        </span>
                      </div>
                      <div className="actions">
                        {run && (
                          <span className={`pill pill--sm ${run.ok ? "pill--ok" : "pill--bad"}`}>
                            {run.ok ? "OK" : "Falla"}
                          </span>
                        )}
                        <button
                          className="btn btn--primary btn--sm"
                          onClick={() => runOneTest(item.id)}
                          disabled={Boolean(testBusy)}
                        >
                          {busy ? "Ejecutando…" : "Ejecutar"}
                        </button>
                      </div>
                    </div>
                    <p className="hint">{item.detail}</p>
                    {run && (
                      <div className="story-test__result">
                        <span className="hint">
                          {shortDate(run.checked_at)} · {(run.ms / 1000).toFixed(1)} s ·{" "}
                          {(run.calls || []).length} llamada(s)
                        </span>
                        {run.error ? (
                          <p className="story-test__error">{run.error}</p>
                        ) : (
                          <p>{run.output}</p>
                        )}
                        {(run.calls || []).map((call, index) => (
                          <div className="story-test__call" key={`${item.id}-call-${index}`}>
                            <span className="tag">{call.model || "sin modelo"}</span>
                            <span className="hint">{call.ms} ms</span>
                            <p className="hint hint--mono">{call.prompt}</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {story && (
        <div
          className="modal"
          role="dialog"
          aria-modal="true"
          aria-label={story.title}
          onClick={() => setStory(null)}
        >
          <div className="modal__panel" onClick={(event) => event.stopPropagation()}>
            <div className="modal__head">
              <div>
                <h2>{story.title}</h2>
                <p className="hint">
                  {story.category_label} · {story.stats?.scenes} escenas ·{" "}
                  {story.stats?.lines} líneas · {story.stats?.words} palabras ·{" "}
                  {shortDate(story.created_at)}
                </p>
              </div>
              <button className="btn btn--ghost btn--sm" onClick={() => setStory(null)}>
                Cerrar
              </button>
            </div>

            <div className="modal__body">
              <h3 className="modal__title">Cómo se generó</h3>
              <div className="story-info">
                <div className="story-info__row">
                  <span>Idea original</span>
                  <span>{story.generation?.idea || story.prompt || "—"}</span>
                </div>
                <div className="story-info__row">
                  <span>Descripción</span>
                  <span>{story.description || "—"}</span>
                </div>
                <div className="story-info__row">
                  <span>Elementos principales</span>
                  <span>{story.elements || "—"}</span>
                </div>
                <div className="story-info__row">
                  <span>Prompt inicial</span>
                  <span>{story.prompt || "—"}</span>
                </div>
                <div className="story-info__row">
                  <span>Duración</span>
                  <span>
                    {story.generation?.minutes
                      ? `${story.generation.minutes} min · ~${story.generation.target_words} palabras`
                      : "—"}
                    {story.stats?.narration_minutes
                      ? ` · narración ≈ ${story.stats.narration_minutes} min`
                      : ""}
                  </span>
                </div>
                <div className="story-info__row">
                  <span>Modelos</span>
                  <span>
                    orquestador {story.generation?.orchestrator || story.orchestrator || "—"} ·
                    redactor {story.generation?.writer || story.model || "—"}
                  </span>
                </div>
                <div className="story-info__row">
                  <span>Generación</span>
                  <span>
                    {story.generation?.seconds ? `${story.generation.seconds} s` : "—"}
                    {story.generation?.retries
                      ? ` · ${story.generation.retries} reintento(s)`
                      : ""}
                  </span>
                </div>
              </div>

              <h3 className="modal__title">Pasos de los agentes</h3>
              <div className="story-steps">
                {(story.generation?.steps || []).length === 0 && (
                  <p className="hint">Esta historia se guardó sin pasos registrados.</p>
                )}
                {(story.generation?.steps || []).map((entry, index) => (
                  <div className="story-steps__item" key={`step-${index}`}>
                    <span className="story-steps__meta">
                      <span className="tag">{entry.agent}</span>
                      {entry.model ? <span className="hint">{entry.model}</span> : null}
                    </span>
                    <span>{entry.text}</span>
                  </div>
                ))}
              </div>

              <h3 className="modal__title">Audio</h3>
              <div className="story-audio">
                <div className="story-audio__head">
                  <div>
                    <strong>Audio de la historia</strong>
                    <span className="hint">
                      {audioRunning
                        ? audio?.label
                        : storyAudio?.seconds
                        ? `${storyAudio.seconds} s · ${(storyAudio.bytes / 1048576).toFixed(1)} MB`
                        : "Todavía no se generó el audio de esta historia."}
                    </span>
                  </div>
                  <div className="actions">
                    <button
                      className="btn btn--primary btn--sm"
                      onClick={startAudio}
                      disabled={audioRunning}
                    >
                      {audioRunning
                        ? `Generando… ${audio?.percent || 0}%`
                        : storyAudio?.url
                        ? "Regenerar audio"
                        : "Generar audio"}
                    </button>
                    {storyAudio?.url && !audioRunning && (
                      <a
                        className="btn btn--ghost btn--sm"
                        href={`${api}/api/stories/audio/${encodeURIComponent(story.id)}.wav?download=1`}
                        download={`${story.id}.wav`}
                      >
                        Exportar WAV
                      </a>
                    )}
                  </div>
                </div>

                {audioRunning && (
                  <div className="story-progress__bar">
                    <i style={{ width: `${audio?.percent || 0}%` }} />
                  </div>
                )}

                {storyAudio?.url && !audioRunning && (
                  <audio
                    key={`${storyAudio.url}-${storyAudio.updated || ""}`}
                    controls
                    src={`${api}${storyAudio.url}?v=${storyAudio.updated || ""}`}
                  />
                )}

                {(audioMsg || audioError) && <p className="hint">{audioMsg || audioError}</p>}
              </div>

              <h3 className="modal__title">Historia</h3>
              {story.premise && <p className="hint">{story.premise}</p>}
              {story.scenes?.map((scene) => (
                <div className="story-scene" key={scene.number}>
                  <h3>
                    {scene.number}. {scene.title}
                  </h3>
                  {(scene.lines || []).map((line, index) => (
                    <p className="story-line" key={`${scene.number}-${index}`}>
                      <span className="story-speaker">{line.participant}</span> {line.text}
                    </p>
                  ))}
                  {scene.review?.edited && <p className="hint">Escena corregida por el editor.</p>}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
