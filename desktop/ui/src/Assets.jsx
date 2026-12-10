import React, { useEffect, useState } from "react";

// Catálogo activo de assets para los videos Roblox: personajes, escenas, props,
// criaturas, SFX y música de fondo + creador offline de personajes Roblox.
const KIND_LABEL = {
  personaje: "Personaje",
  escena: "Escena",
  prop: "Prop",
  sonido: "Sonido",
  otro: "Otro",
};

const EMPTY = {
  name: "",
  kind: "personaje",
  audio_role: "sfx",
  tags: "",
  notes: "",
  data_url: "",
};

const EMPTY_CHAR = {
  name: "",
  like: "ben",
  shirt_from: "ben",
  pants_from: "ben",
  hair_from: "ben",
  bald: false,
  skin: "light",
  height: 1.0,
  role: "",
  face_data_url: "",
};

export default function Assets({ enginePort }) {
  const api = `http://127.0.0.1:${enginePort || 8799}`;
  const [items, setItems] = useState([]);
  const [kinds, setKinds] = useState(Object.keys(KIND_LABEL));
  const [form, setForm] = useState(EMPTY);
  const [file, setFile] = useState(null);
  const [editId, setEditId] = useState("");
  const [edit, setEdit] = useState(EMPTY);
  const [editFile, setEditFile] = useState(null);
  const [filter, setFilter] = useState("");
  const [tagFilter, setTagFilter] = useState("");
  const [query, setQuery] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);

  const [charOpen, setCharOpen] = useState(false);
  const [charOptions, setCharOptions] = useState({ cast: [], skins: {} });
  const [charForm, setCharForm] = useState(EMPTY_CHAR);
  const [charFace, setCharFace] = useState(null);
  const [charMsg, setCharMsg] = useState("");
  const [charBusy, setCharBusy] = useState(false);

  const set = (key, value) => setForm((prev) => ({ ...prev, [key]: value }));
  const setEditField = (key, value) => setEdit((prev) => ({ ...prev, [key]: value }));
  const setChar = (key, value) => setCharForm((prev) => ({ ...prev, [key]: value }));

  const readFile = (selected) =>
    new Promise((resolve, reject) => {
      if (!selected) {
        resolve("");
        return;
      }
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("No se pudo leer el archivo."));
      reader.readAsDataURL(selected);
    });

  const load = async () => {
    try {
      const params = new URLSearchParams();
      if (filter) params.set("kind", filter);
      if (tagFilter) params.set("tag", tagFilter);
      if (query.trim()) params.set("q", query.trim());
      const response = await fetch(`${api}/api/assets?${params.toString()}`, {
        cache: "no-store",
      });
      const data = await response.json();
      setItems(data.items || []);
      if (Array.isArray(data.kinds) && data.kinds.length) setKinds(data.kinds);
    } catch {
      setItems([]);
    }
  };

  const loadOptions = async () => {
    try {
      const response = await fetch(`${api}/api/assets/options`, { cache: "no-store" });
      const data = await response.json();
      if (data.ok) {
        setCharOptions({ cast: data.cast || [], skins: data.skins || {} });
      }
    } catch {
      // keep defaults
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, filter, tagFilter]);

  useEffect(() => {
    loadOptions();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api]);

  const create = async () => {
    setMsg("");
    if (!form.name.trim()) {
      setMsg("El asset necesita un nombre.");
      return;
    }
    setBusy(true);
    try {
      const dataUrl = await readFile(file);
      const response = await fetch(`${api}/api/assets`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...form, data_url: dataUrl || undefined }),
      });
      const data = await response.json();
      if (!data.ok) {
        setMsg(data.error || "No se pudo crear el asset.");
        return;
      }
      setForm(EMPTY);
      setFile(null);
      setMsg("Asset creado.");
      load();
    } catch (error) {
      setMsg(error.message || "No se pudo crear el asset.");
    } finally {
      setBusy(false);
    }
  };

  const createCharacter = async () => {
    setCharMsg("");
    if (!charForm.name.trim()) {
      setCharMsg("Escribí un nombre corto (ej. profe_luis).");
      return;
    }
    setCharBusy(true);
    try {
      const faceDataUrl = await readFile(charFace);
      const response = await fetch(`${api}/api/assets/character`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...charForm,
          height: Number(charForm.height) || 1.0,
          face_data_url: faceDataUrl || undefined,
        }),
      });
      const data = await response.json();
      if (!data.ok) {
        setCharMsg(data.error || "No se pudo crear el personaje.");
        return;
      }
      setCharForm(EMPTY_CHAR);
      setCharFace(null);
      setCharMsg(`Personaje «${data.asset?.name}» listo para usar en Roblox.`);
      load();
      loadOptions();
    } catch (error) {
      setCharMsg(error.message || "No se pudo crear el personaje.");
    } finally {
      setCharBusy(false);
    }
  };

  const startEdit = (item) => {
    setEditId(item.id);
    setEditFile(null);
    setEdit({
      name: item.name || "",
      kind: item.kind || "otro",
      audio_role: item.meta?.audio_role || ((item.tags || []).includes("musica") ? "musica" : "sfx"),
      tags: (item.tags || []).join(", "),
      notes: item.notes || "",
      data_url: "",
    });
    setMsg("");
  };

  const saveEdit = async (id) => {
    setBusy(true);
    setMsg("");
    try {
      const dataUrl = await readFile(editFile);
      const response = await fetch(`${api}/api/assets/${encodeURIComponent(id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...edit, data_url: dataUrl || undefined }),
      });
      const data = await response.json();
      if (!data.ok) {
        setMsg(data.error || "No se pudo guardar.");
        return;
      }
      setEditId("");
      load();
    } catch (error) {
      setMsg(error.message || "No se pudo guardar.");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id) => {
    try {
      await fetch(`${api}/api/assets/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (editId === id) setEditId("");
      load();
    } catch {
      setMsg("No se pudo borrar el asset.");
    }
  };

  const isImage = (item) => String(item.mime || "").startsWith("image/");
  const isAudio = (item) => String(item.mime || "").startsWith("audio/");

  const quickChips = [
    { label: "Todos", kind: "", tag: "" },
    { label: "Personajes", kind: "personaje", tag: "" },
    { label: "Escenas", kind: "escena", tag: "" },
    { label: "Props", kind: "prop", tag: "" },
    { label: "Criaturas", kind: "prop", tag: "criatura" },
    { label: "SFX", kind: "sonido", tag: "sfx" },
    { label: "Música", kind: "sonido", tag: "musica" },
  ];

  return (
    <main className="grid">
      <div className="col">
        <section className="card">
          <div className="card__head">
            <div>
              <h2>Nuevo asset</h2>
              <p className="hint">
                Subí música instrumental, efectos de sonido, caras o notas de escena (máx. 25 MB).
                La tab Roblox usa este catálogo directamente.
              </p>
            </div>
          </div>

          <label className="field">
            <span className="field__label">Nombre</span>
            <input
              className="input"
              value={form.name}
              placeholder="Música suspenso pueblo"
              onChange={(event) => set("name", event.target.value)}
            />
          </label>

          <div className="story-draft__row">
            <label className="field">
              <span className="field__label">Tipo</span>
              <select
                className="input"
                value={form.kind}
                onChange={(event) => set("kind", event.target.value)}
              >
                {kinds.map((kind) => (
                  <option key={kind} value={kind}>
                    {KIND_LABEL[kind] || kind}
                  </option>
                ))}
              </select>
            </label>

            {form.kind === "sonido" ? (
              <label className="field">
                <span className="field__label">Uso del audio</span>
                <select
                  className="input"
                  value={form.audio_role}
                  onChange={(event) => set("audio_role", event.target.value)}
                >
                  <option value="sfx">Efecto (SFX)</option>
                  <option value="musica">Música de fondo</option>
                </select>
              </label>
            ) : (
              <label className="field">
                <span className="field__label">Etiquetas</span>
                <input
                  className="input"
                  value={form.tags}
                  placeholder="escuela, rojo"
                  onChange={(event) => set("tags", event.target.value)}
                />
              </label>
            )}
          </div>

          <label className="field">
            <span className="field__label">Archivo (opcional)</span>
            <input
              className="input"
              type="file"
              onChange={(event) => setFile(event.target.files?.[0] || null)}
            />
          </label>

          <label className="field">
            <span className="field__label">Notas</span>
            <textarea
              className="input ai-textarea"
              value={form.notes}
              placeholder="Cuándo usarlo o detalles del estilo."
              onChange={(event) => set("notes", event.target.value)}
            />
          </label>

          <div className="actions actions--end">
            {msg && <span className="hint">{msg}</span>}
            <button className="btn btn--primary btn--sm" onClick={create} disabled={busy}>
              {busy ? "Guardando…" : "Crear asset"}
            </button>
          </div>
        </section>

        <section className="card">
          <div className="card__head">
            <div>
              <h2>Crear personaje Roblox</h2>
              <p className="hint">
                Mezclá ropa, pelo y tono de piel de los avatares integrados (100% offline).
              </p>
            </div>
            <button
              className="btn btn--ghost btn--sm"
              onClick={() => setCharOpen((prev) => !prev)}
            >
              {charOpen ? "Ocultar" : "Abrir"}
            </button>
          </div>

          {charOpen && (
            <>
              <div className="story-draft__row">
                <label className="field">
                  <span className="field__label">ID / Nombre corto</span>
                  <input
                    className="input"
                    value={charForm.name}
                    placeholder="profe_luis"
                    onChange={(event) => setChar("name", event.target.value)}
                  />
                </label>
                <label className="field">
                  <span className="field__label">Altura</span>
                  <select
                    className="input"
                    value={String(charForm.height)}
                    onChange={(event) => setChar("height", Number(event.target.value))}
                  >
                    <option value="0.95">Chico bajo (0.95)</option>
                    <option value="1">Chico estándar (1.0)</option>
                    <option value="1.15">Adulto (1.15)</option>
                    <option value="1.25">Alto / jefe (1.25)</option>
                  </select>
                </label>
              </div>

              <div className="story-draft__row">
                <label className="field">
                  <span className="field__label">Base</span>
                  <select
                    className="input"
                    value={charForm.like}
                    onChange={(event) => {
                      const val = event.target.value;
                      setCharForm((prev) => ({
                        ...prev,
                        like: val,
                        shirt_from: prev.shirt_from === prev.like ? val : prev.shirt_from,
                        pants_from: prev.pants_from === prev.like ? val : prev.pants_from,
                        hair_from: prev.hair_from === prev.like ? val : prev.hair_from,
                      }));
                    }}
                  >
                    {charOptions.cast.map((name) => (
                      <option key={name} value={name}>{name}</option>
                    ))}
                  </select>
                </label>

                <label className="field">
                  <span className="field__label">Tono de piel</span>
                  <select
                    className="input"
                    value={charForm.skin}
                    onChange={(event) => setChar("skin", event.target.value)}
                  >
                    {Object.entries(charOptions.skins || {}).map(([key, hex]) => (
                      <option key={key} value={key}>{key} ({hex})</option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="story-draft__row">
                <label className="field">
                  <span className="field__label">Camisa de</span>
                  <select
                    className="input"
                    value={charForm.shirt_from}
                    onChange={(event) => setChar("shirt_from", event.target.value)}
                  >
                    {charOptions.cast.map((name) => (
                      <option key={name} value={name}>{name}</option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span className="field__label">Pantalón de</span>
                  <select
                    className="input"
                    value={charForm.pants_from}
                    onChange={(event) => setChar("pants_from", event.target.value)}
                  >
                    {charOptions.cast.map((name) => (
                      <option key={name} value={name}>{name}</option>
                    ))}
                  </select>
                </label>
              </div>

              <div className="story-draft__row">
                <label className="field">
                  <span className="field__label">Pelo / sombrero de</span>
                  <select
                    className="input"
                    value={charForm.hair_from}
                    disabled={charForm.bald}
                    onChange={(event) => setChar("hair_from", event.target.value)}
                  >
                    {charOptions.cast.map((name) => (
                      <option key={name} value={name}>{name}</option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span className="field__label">Rol en historias</span>
                  <input
                    className="input"
                    value={charForm.role}
                    placeholder="profesor estricto, vecino raro…"
                    onChange={(event) => setChar("role", event.target.value)}
                  />
                </label>
              </div>

              <label className="check">
                <input
                  type="checkbox"
                  checked={charForm.bald}
                  onChange={(event) => setChar("bald", event.target.checked)}
                />
                <span>Sin pelo ni sombrero</span>
              </label>

              <label className="field">
                <span className="field__label">Cara personalizada (.png opcional)</span>
                <input
                  className="input"
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={(event) => setCharFace(event.target.files?.[0] || null)}
                />
              </label>

              <div className="actions actions--end">
                {charMsg && <span className="hint">{charMsg}</span>}
                <button
                  className="btn btn--primary btn--sm"
                  onClick={createCharacter}
                  disabled={charBusy}
                >
                  {charBusy ? "Construyendo…" : "Crear personaje 3D"}
                </button>
              </div>
            </>
          )}
        </section>
      </div>

      <div className="col col--wide">
        <section className="card">
          <div className="card__head">
            <div>
              <h2>Catálogo del motor</h2>
              <p className="hint">{items.length} asset(s) disponibles para Roblox.</p>
            </div>
          </div>

          <div className="actions" style={{ marginBottom: 10, flexWrap: "wrap" }}>
            {quickChips.map((chip) => {
              const active = filter === chip.kind && tagFilter === chip.tag;
              return (
                <button
                  key={chip.label}
                  className={`btn btn--sm ${active ? "btn--primary" : "btn--ghost"}`}
                  onClick={() => {
                    setFilter(chip.kind);
                    setTagFilter(chip.tag);
                  }}
                >
                  {chip.label}
                </button>
              );
            })}
          </div>

          <div className="toolbar">
            <select
              className="input input--sm"
              value={filter}
              onChange={(event) => {
                setFilter(event.target.value);
                setTagFilter("");
              }}
            >
              <option value="">Todos</option>
              {kinds.map((kind) => (
                <option key={kind} value={kind}>
                  {KIND_LABEL[kind] || kind}
                </option>
              ))}
            </select>
            <input
              className="input input--sm"
              value={query}
              placeholder="Buscar nombre, id del motor, nota o etiqueta"
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") load();
              }}
            />
            <button className="btn btn--ghost btn--sm" onClick={load}>
              Buscar
            </button>
          </div>

          {items.length === 0 && <p className="hint">Todavía no hay assets con ese filtro.</p>}

          <div className="asset-list">
            {items.map((item) => (
              <div className="asset-card" key={item.id}>
                {editId === item.id ? (
                  <div className="asset-card__body">
                    <div className="story-draft__row">
                      <label className="field">
                        <span className="field__label">Nombre</span>
                        <input
                          className="input"
                          value={edit.name}
                          onChange={(event) => setEditField("name", event.target.value)}
                        />
                      </label>
                      <label className="field">
                        <span className="field__label">Tipo</span>
                        <select
                          className="input"
                          value={edit.kind}
                          onChange={(event) => setEditField("kind", event.target.value)}
                        >
                          {kinds.map((kind) => (
                            <option key={kind} value={kind}>
                              {KIND_LABEL[kind] || kind}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                    {edit.kind === "sonido" && (
                      <label className="field">
                        <span className="field__label">Uso del audio</span>
                        <select
                          className="input"
                          value={edit.audio_role}
                          onChange={(event) => setEditField("audio_role", event.target.value)}
                        >
                          <option value="sfx">Efecto (SFX)</option>
                          <option value="musica">Música de fondo</option>
                        </select>
                      </label>
                    )}
                    <label className="field">
                      <span className="field__label">Etiquetas</span>
                      <input
                        className="input"
                        value={edit.tags}
                        onChange={(event) => setEditField("tags", event.target.value)}
                      />
                    </label>
                    <label className="field">
                      <span className="field__label">Notas</span>
                      <textarea
                        className="input ai-textarea"
                        value={edit.notes}
                        onChange={(event) => setEditField("notes", event.target.value)}
                      />
                    </label>
                    <label className="field">
                      <span className="field__label">Reemplazar archivo</span>
                      <input
                        className="input"
                        type="file"
                        onChange={(event) => setEditFile(event.target.files?.[0] || null)}
                      />
                    </label>
                    <div className="actions actions--end">
                      <button className="btn btn--ghost btn--sm" onClick={() => setEditId("")}>
                        Cancelar
                      </button>
                      <button
                        className="btn btn--primary btn--sm"
                        onClick={() => saveEdit(item.id)}
                        disabled={busy}
                      >
                        Guardar
                      </button>
                    </div>
                  </div>
                ) : (
                  <>
                    <div className="asset-card__head">
                      {isImage(item) ? (
                        <img
                          className="asset-card__thumb"
                          src={`${api}/api/assets/file/${item.file}`}
                          alt={item.name}
                        />
                      ) : (
                        <span className="asset-card__icon">
                          {(KIND_LABEL[item.kind] || "?").slice(0, 1)}
                        </span>
                      )}
                      <div>
                        <strong>{item.name}</strong>
                        <span className="hint">
                          {KIND_LABEL[item.kind] || item.kind}
                          {item.meta?.engine_id ? ` · id: ${item.meta.engine_id}` : ""}
                          {item.size ? ` · ${Math.round(item.size / 1024)} KB` : ""}
                        </span>
                      </div>
                    </div>
                    {isAudio(item) && item.file && (
                      <audio
                        className="asset-card__audio"
                        controls
                        preload="none"
                        src={`${api}/api/assets/file/${item.file}`}
                      />
                    )}
                    {item.notes && <p className="hint">{item.notes}</p>}
                    {item.tags?.length > 0 && (
                      <div className="actions">
                        {item.tags.map((tag) => (
                          <span className="tag" key={tag}>
                            {tag}
                          </span>
                        ))}
                      </div>
                    )}
                    <div className="actions actions--end">
                      {item.file && (
                        <a
                          className="btn btn--ghost btn--sm"
                          href={`${api}/api/assets/file/${item.file}`}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Abrir
                        </a>
                      )}
                      <button className="btn btn--ghost btn--sm" onClick={() => startEdit(item)}>
                        Editar
                      </button>
                      <button className="btn btn--danger btn--sm" onClick={() => remove(item.id)}>
                        Borrar
                      </button>
                    </div>
                  </>
                )}
              </div>
            ))}
          </div>
        </section>
      </div>
    </main>
  );
}
