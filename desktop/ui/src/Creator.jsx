import React, { useEffect, useMemo, useRef, useState } from "react";

const DEFAULT_PARTICIPANT = { name: "Narrador", voice: "ef_dora", role: "narrador", personality: "" };
const FALLBACK_VOICES = {
  kokoro: ["ef_dora", "em_alex", "em_santa"],
  supertonic: ["F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5"],
};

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

export default function Creator({ enginePort, engine }) {
  const api = `http://127.0.0.1:${enginePort || 8799}`;
  const [status, setStatus] = useState(null);
  const [items, setItems] = useState([]);
  const [voices, setVoices] = useState(FALLBACK_VOICES);
  const [form, setForm] = useState({
    title: "",
    description: "",
    prompt: "",
    category: "terror",
    scenes: 4,
    model: "",
  });
  const [participants, setParticipants] = useState([{ ...DEFAULT_PARTICIPANT }]);
  const [msg, setMsg] = useState("");
  const [previewing, setPreviewing] = useState("");
  const [previewMsg, setPreviewMsg] = useState("");
  const [story, setStory] = useState(null);
  const [audioMsg, setAudioMsg] = useState("");
  const [catEditing, setCatEditing] = useState(false);
  const [catDraft, setCatDraft] = useState([]);
  const [catMsg, setCatMsg] = useState("");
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
    const out = [];
    for (const [engineName, list] of Object.entries(voices || {})) {
      for (const voice of list || []) {
        out.push({
          value: voice,
          engine: engineName,
          label: `${engineName === "kokoro" ? "Kokoro" : "Supertonic"} · ${voice}`,
        });
      }
    }
    return out;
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
        const engines = data?.engines || {};
        const next = {};
        for (const [key, meta] of Object.entries(engines)) {
          if (Array.isArray(meta?.voices) && meta.voices.length) next[key] = meta.voices;
        }
        if (Object.keys(next).length) setVoices(next);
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

  // El motor propone el modelo más chico instalado para el creador.
  useEffect(() => {
    if (!status?.model) return;
    setForm((prev) => (prev.model ? prev : { ...prev, model: status.model }));
  }, [status?.model]);

  const set = (key, value) => setForm((prev) => ({ ...prev, [key]: value }));

  const addParticipant = () => {
    setParticipants((prev) => [
      ...prev,
      {
        id: nextId.current++,
        name: `Personaje ${prev.length}`,
        voice: voiceOptions[0]?.value || "ef_dora",
        role: "personaje",
        personality: "",
      },
    ]);
  };

  const editParticipant = (id, key, value) =>
    setParticipants((prev) => prev.map((item) => (item.id === id ? { ...item, [key]: value } : item)));

  const removeParticipant = (id) =>
    setParticipants((prev) => prev.filter((item) => item.id !== id));

  // La voz pertenece a un motor (kokoro o supertonic): hay que decirle cuál.
  const engineFor = (voice) =>
    Object.entries(voices || {}).find(([, list]) => (list || []).includes(voice))?.[0] ||
    voiceOptions[0]?.engine ||
    "kokoro";

  const previewVoice = async (voice) => {
    if (previewing) return;
    setPreviewing(voice);
    setPreviewMsg("");
    try {
      const response = await fetch(`${api}/api/tts/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tts: { engine: engineFor(voice), voice } }),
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

  const generate = async () => {
    setMsg("");
    if (!form.description.trim() && !form.prompt.trim()) {
      setMsg("Escribí una descripción o un prompt inicial.");
      return;
    }
    if (!participants.length) {
      setMsg("Agregá al menos un participante con su voz.");
      return;
    }
    const body = {
      ...form,
      model: form.model || status?.model || "",
      scenes: Number(form.scenes) || 4,
      participants: participants.map(({ name, voice, role, personality }) => ({
        name,
        voice,
        role,
        personality,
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
    setCatEditing(true);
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
      setCatEditing(false);
    } catch {
      setCatMsg("El motor local no responde.");
    }
  };

  return (
    <main className="grid">
      <div className="col">
        <section className="card">
          <div className="card__head">
            <div>
              <h2>Nueva historia</h2>
              <p className="hint">
                Un equipo de agentes escribe la historia y la guarda como archivo JSON
                para reproducirla después.
              </p>
            </div>
            <span className={`pill pill--sm ${engine === "ok" ? "pill--ok" : "pill--bad"}`}>
              <i className={`dot dot--${engine === "ok" ? "ok" : "bad"}`} />
              {engine === "ok" ? "Motor activo" : "Motor sin conexión"}
            </span>
          </div>

          <label className="field">
            <span className="field__label">Título (opcional)</span>
            <input
              className="input"
              value={form.title}
              placeholder="La casa de al lado"
              onChange={(event) => set("title", event.target.value)}
            />
          </label>

          <label className="field">
            <span className="field__label">Categoría</span>
            <select
              className="input"
              value={form.category}
              onChange={(event) => set("category", event.target.value)}
            >
              {(categories.length
                ? categories
                : [{ id: "terror", label: "Terror" }, { id: "reddit", label: "Historias de Reddit" }]
              ).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
            {categories.find((item) => item.id === form.category)?.brief && (
              <span className="hint">{categories.find((item) => item.id === form.category).brief}</span>
            )}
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
            <span className="field__label">Escenas</span>
            <input
              className="input"
              type="number"
              min="1"
              max="8"
              value={form.scenes}
              onChange={(event) => set("scenes", event.target.value)}
            />
            <span className="hint">Cada escena pasa por guion, revisión de narrativa y de personajes.</span>
          </label>

          <label className="field">
            <span className="field__label">Modelo</span>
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
            <span className="hint">
              Por defecto se usa el modelo más chico instalado: cada historia hace muchas
              llamadas al modelo.
            </span>
          </label>

          <div className="card__head">
            <div>
              <h2>Participantes</h2>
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

          <div className="actions actions--end">
            {msg && <span className="hint">{msg}</span>}
            <button className="btn btn--primary" onClick={generate} disabled={running}>
              {running ? "Generando…" : "Generar historia"}
            </button>
          </div>
        </section>
      </div>

      <div className="col">
        <section className="card">
          <div className="card__head">
            <div>
              <h2>Equipo de agentes</h2>
              <p className="hint">
                Arquitecto, guionista, crítico de narrativa, validador de personajes y editor.
              </p>
            </div>
            <span className={`pill pill--sm ${running ? "pill--pending" : "pill--idle"}`}>
              {running ? `${status?.percent || 0}%` : status?.step === "error" ? "Error" : "En espera"}
            </span>
          </div>

          {running && (
            <div className="story-progress">
              <div className="story-progress__bar">
                <i style={{ width: `${status?.percent || 0}%` }} />
              </div>
              <div className="story-progress__meta">
                <span>
                  <strong>{status?.step || "agente"}</strong> · {status?.label || "trabajando…"}
                </span>
                <span>
                  {status?.percent || 0}%
                  {status?.retries ? ` · ${status.retries} reintento(s)` : ""}
                </span>
              </div>
            </div>
          )}

          {status?.error && <div className="banner banner--bad">{status.error}</div>}
          {status?.story_id && !running && !status?.error && (
            <div className="banner banner--ok">
              Historia guardada como <code>{status.story_id}.json</code>.
              <button className="btn btn--ghost btn--sm" onClick={() => openStory(status.story_id)}>
                Ver
              </button>
            </div>
          )}

          <div className="story-log">
            {log.length === 0 && <p className="hint">Todavía no generaste ninguna historia.</p>}
            {log.map((entry, index) => (
              <div className="story-log__item" key={`${entry.at}-${index}`}>
                <span className="tag">{entry.agent}</span>
                <span>{entry.text}</span>
              </div>
            ))}
          </div>

          {status?.dir && <p className="hint hint--mono">{status.dir}</p>}
        </section>

        <section className="card">
          <div className="card__head">
            <div>
              <h2>Categorías</h2>
              <p className="hint">
                El nombre, la consigna y el system prompt que reciben los agentes en cada
                categoría.
              </p>
            </div>
            {catEditing ? (
              <div className="actions">
                <button className="btn btn--ghost btn--sm" onClick={() => setCatEditing(false)}>
                  Cancelar
                </button>
                <button className="btn btn--primary btn--sm" onClick={saveCategories}>
                  Guardar
                </button>
              </div>
            ) : (
              <button className="btn btn--ghost btn--sm" onClick={startCategories}>
                Editar
              </button>
            )}
          </div>

          {!catEditing && (
            <div className="story-log">
              {categories.map((item) => (
                <div className="story-log__item" key={item.id}>
                  <span className="tag">{item.id}</span>
                  <span>
                    <strong>{item.label}</strong>
                    {item.brief ? ` · ${item.brief}` : ""}
                  </span>
                </div>
              ))}
            </div>
          )}

          {catEditing && (
            <>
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
            </>
          )}
        </section>

        <section className="card">
          <div className="card__head">
            <div>
              <h2>Historias guardadas</h2>
              <p className="hint">{items.length} archivo(s) JSON en disco.</p>
            </div>
            <button className="btn btn--ghost btn--sm" onClick={loadItems}>
              Actualizar
            </button>
          </div>

          {items.length === 0 && <p className="hint">Todavía no hay historias.</p>}
          {items.map((item) => (
            <div className="story-row" key={item.id}>
              <div>
                <strong>{item.title}</strong>
                <span className="hint">
                  {item.category_label} · {item.scenes} escenas · {item.words} palabras ·{" "}
                  {shortDate(item.created_at)}
                  {item.has_audio ? " · audio listo" : ""}
                </span>
              </div>
              <div className="actions">
                <button className="btn btn--ghost btn--sm" onClick={() => openStory(item.id)}>
                  Ver
                </button>
                <button className="btn btn--danger btn--sm" onClick={() => removeStory(item.id)}>
                  Borrar
                </button>
              </div>
            </div>
          ))}
        </section>
      </div>

      {story && (
        <div className="col col--wide">
          <section className="card">
            <div className="card__head">
              <div>
                <h2>{story.title}</h2>
                <p className="hint">
                  {story.category_label} · {story.stats?.scenes} escenas ·{" "}
                  {story.stats?.lines} líneas · {story.stats?.words} palabras · modelo{" "}
                  {story.model}
                </p>
              </div>
              <button className="btn btn--ghost btn--sm" onClick={() => setStory(null)}>
                Cerrar
              </button>
            </div>

            <p className="hint">{story.premise}</p>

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
          </section>
        </div>
      )}
    </main>
  );
}
