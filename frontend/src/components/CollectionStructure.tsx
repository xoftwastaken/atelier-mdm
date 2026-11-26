"use client";

import { ArrowUpRight, Layers3, Plus, Shirt } from "lucide-react";
import { useState } from "react";
import { labels, Row } from "@/lib/api";

export default function CollectionStructure({
  initialCapsule, initialLook, capsules, looks, links, items, canEdit, onNewCapsule, onNewLook,
  onRename, onDelete, onOpen, onAdd, onRemove,
}: {
  initialCapsule: string;
  initialLook: string;
  capsules: Row[];
  looks: Row[];
  links: Row[];
  items: Row[];
  canEdit: (collection?: string) => boolean;
  onNewCapsule: () => void;
  onNewLook: (capsule: Row) => void;
  onRename: (kind: "capsules" | "looks", record: Row) => void;
  onDelete: (kind: "capsules" | "looks", record: Row) => void;
  onOpen: (item: Row) => void;
  onAdd: (look: Row, item: Row) => Promise<void>;
  onRemove: (link: Row) => Promise<void>;
}) {
  const [selectedCapsule, setCapsule] = useState(initialCapsule);
  const [selectedLook, setLook] = useState(initialLook);
  const [query, setQuery] = useState("");
  const [candidate, setCandidate] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const capsule = capsules.find(c => c.id === selectedCapsule) || capsules[0];
  const capsuleLooks = looks.filter(look => look.capsule === capsule?.id);
  const look = capsuleLooks.find(l => l.id === selectedLook) || capsuleLooks[0];
  const records = new Map(items.map(item => [item.id, item]));
  const composition = links.filter(link => link.look === look?.id && records.has(link.item));
  const linkedItems = new Set(composition.map(link => link.item));
  const editable = Boolean(capsule && canEdit(capsule.collection));
  const candidates = items.filter(item =>
    item.state !== "archived" &&
    !item.merged_into && canEdit(item.collection) &&
    !linkedItems.has(item.id) &&
    `${item.title} ${item.code}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  );
  async function change(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
      setCandidate("");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Не удалось изменить состав.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="collection-structure" aria-label="Структура коллекций">
      <div className="structure-panel">
        <div className="section-heading">
          <h2>Капсулы</h2>
          {canEdit() && <button className="button small" onClick={onNewCapsule}><Plus size={16} /> Новая капсула</button>}
        </div>
        {capsules.length === 0 && <p className="muted">Капсула объединяет образы коллекции. Например, «Вечерняя линия» для осеннего показа.</p>}
        {capsules.map(c => (
          <button type="button" key={c.id} className="structure-option"
            aria-pressed={capsule?.id === c.id} disabled={busy}
            onClick={() => { setCapsule(c.id); setLook(""); setQuery(""); setCandidate(""); setError(""); }}>
            <Layers3 size={18} />
            <span><strong>{c.title}</strong><small>{c.collection_title}</small></span>
          </button>
        ))}
      </div>
      {capsule && <div className="structure-panel">
        <div className="section-heading">
          <div><p className="muted">{capsule.collection_title}</p><h2>{capsule.title}</h2></div>
          {editable && <button className="button small" onClick={() => onNewLook(capsule)}><Plus size={16} /> Новый образ</button>}
        </div>
        {editable && <details className="structure-controls">
          <summary>Управление капсулой</summary>
          <button className="button small" onClick={() => onRename("capsules", capsule)}>Переименовать</button>
          <button className="button small danger-text" onClick={() => onDelete("capsules", capsule)}>Удалить капсулу</button>
        </details>}
        {capsuleLooks.length === 0 && <p className="muted">Образ — комплект моделей для показа или съёмки. Создайте образ, чтобы собрать его состав.</p>}
        {capsuleLooks.length > 0 && <div className="structure-looks" role="group" aria-label="Образы капсулы">
          {capsuleLooks.map(l => <button type="button" key={l.id} className="filter-chip"
            aria-pressed={look?.id === l.id} disabled={busy}
            onClick={() => { setLook(l.id); setQuery(""); setCandidate(""); setError(""); }}>
            <Shirt size={16} /> {l.title}
          </button>)}
        </div>}
        {look && <section aria-label={`Состав образа «${look.title}»`}>
          <div className="section-heading"><h3>Состав образа «{look.title}»</h3></div>
          {editable && <details className="structure-controls">
            <summary>Управление образом</summary>
            <button className="button small" onClick={() => onRename("looks", look)}>Переименовать</button>
            <button className="button small danger-text" onClick={() => onDelete("looks", look)}>Удалить образ</button>
          </details>}
          {composition.length === 0 && <p className="muted">В составе пока нет доступных моделей.</p>}
          <ul className="composition-list">{composition.map(link => {
            const item = records.get(link.item);
            if (!item) return null;
            return <li key={link.id}>
              <button className="text-link" onClick={() => onOpen(item)}>{item.title} <ArrowUpRight size={15} /></button>
              <small>{item.code} · {labels[item.state] || item.state}</small>
              {editable && canEdit(item.collection) && <button type="button" className="button small" disabled={busy}
                aria-label={`Убрать из образа: ${item.title}`} onClick={() => void change(() => onRemove(link))}>Убрать</button>}
            </li>;
          })}</ul>
          {editable && <form className="composition-picker" onSubmit={event => {
            event.preventDefault();
            const item = candidates.find(record => record.id === candidate);
            if (item && !busy) void change(() => onAdd(look, item));
          }}>
            <label>Найти модель<input value={query} onChange={e => { setQuery(e.target.value); setCandidate(""); }}
              placeholder="Название или мастер-код" disabled={busy} /></label>
            <label>Модель<select value={candidate} onChange={e => setCandidate(e.target.value)} disabled={busy || !candidates.length}>
              <option value="">{candidates.length ? "Выберите модель" : "Нет подходящих моделей"}</option>
              {candidates.map(item => <option key={item.id} value={item.id}>{item.title} · {item.code}{item.collection_title && ` · ${item.collection_title}`}</option>)}
            </select></label>
            <button type="submit" className="button dark" disabled={!candidate || busy}><Plus size={16} /> Добавить в образ</button>
          </form>}
          {error && <p className="notice error" role="alert">{error}</p>}
        </section>}
      </div>}
    </section>
  );
}
