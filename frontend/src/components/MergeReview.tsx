"use client";

import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { api, Row, labels } from "@/lib/api";
import { revisionChanges } from "@/lib/mdm";

export type MergeGroup = { title: string; collection?: string; candidates: Row[] };
type Preview = {
  source: Row;
  target: Row;
  transfers: Record<string, number | null>;
  source_publication: boolean;
};

const transferLabels: Record<string, string> = {
  instances: "Изделия на складе",
  assets: "Цифровые материалы",
  looks: "Новые связи с образами",
  reused_looks: "Образы, где уже есть основная запись",
  sources: "Внешние идентификаторы",
};

export default function MergeReview({ base, groups, sourceId, names, canMerge, onClose, onMerged }: {
  base: string;
  groups: MergeGroup[];
  sourceId?: string;
  names: Record<string, string>;
  canMerge: (item: Row) => boolean;
  onClose: () => void;
  onMerged: (id: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [groupIndex, setGroup] = useState(0);
  const [source, setSource] = useState(sourceId || "");
  const [target, setTarget] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const candidates = groups[groupIndex]?.candidates || [];
  const sourceRecord = candidates.find(item => item.id === source);
  const targetRecord = candidates.find(item => item.id === target);
  const available = candidates.filter(canMerge);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  function resetPreview() {
    setPreview(null);
    setConfirmed(false);
    setError("");
  }

  async function compare() {
    setBusy(true);
    resetPreview();
    try {
      setPreview(await api(base + `items/${source}/merge-preview/?target=${encodeURIComponent(target)}`));
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function merge() {
    if (!preview || !confirmed || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(base + `items/${preview.source.id}/merge/`, "POST", {
        target: preview.target.id,
        version: preview.source.version,
        target_version: preview.target.version,
      });
      onMerged(preview.target.id);
    } catch (problem) {
      resetPreview();
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function options(except: string) {
    return available.filter(item => item.id !== except).map(item =>
      <option key={item.id} value={item.id}>{item.title} · {item.code}</option>,
    );
  }

  return <dialog ref={dialog} className="stock-card modal merge-review" aria-labelledby="merge-review-title"
    onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
    <header>
      <h2 id="merge-review-title">{sourceId ? "Объединение записей" : "Возможные дубли моделей"}</h2>
      <button type="button" aria-label="Закрыть" disabled={busy} onClick={onClose}><X size={22} /></button>
    </header>
    {!sourceId && <p>Проверяем совпадения названий внутри каждой коллекции.</p>}
    {!groups.length && <p>Среди проверенных записей совпадений названий внутри коллекций нет.</p>}
    {!sourceId && groups.length > 0 && <label>Группа совпадений
      <select value={groupIndex} disabled={busy} onChange={event => {
        setGroup(Number(event.target.value));
        setSource("");
        setTarget("");
        resetPreview();
      }}>
        {groups.map((group, index) => <option key={index} value={index}>{group.title} · {group.collection}</option>)}
      </select>
    </label>}
    {!sourceId && candidates.length > 0 && <ul className="record-usage">
      {candidates.map(item => <li key={item.id}><strong>{item.code} · {item.title}</strong><small>{labels[item.state]}</small></li>)}
    </ul>}
    {available.length < 2 && candidates.length > 0 && <p>Здесь нет двух записей, доступных вам для объединения.</p>}
    {available.length >= 2 && <>
      <div className="merge-fields">
        <label>Какую запись оставить
          <select value={target} disabled={busy} onChange={event => { setTarget(event.target.value); resetPreview(); }}>
            <option value="">Выберите запись</option>
            {options(source)}
          </select>
        </label>
        <label>Какую запись архивировать
          <select value={source} disabled={busy} onChange={event => { setSource(event.target.value); resetPreview(); }}>
            <option value="">Выберите запись</option>
            {options(target)}
          </select>
        </label>
      </div>
      <button className="button dark" type="button" disabled={busy || !sourceRecord || !targetRecord}
        onClick={() => void compare()}>{busy && !preview ? "Загружаем…" : "Сравнить записи"}</button>
    </>}
    {error && <p className="notice error" role="alert">{error}</p>}
    {preview && <section className="merge-preview" aria-label="Результат сравнения">
      <h3>Останется {preview.target.code}, в архив уйдёт {preview.source.code}</h3>
      <p>В основной карточке сохранятся её данные. Она станет черновиком для повторного согласования.</p>
      {preview.source_publication && <p>Публикация архивируемой записи будет снята с витрины.</p>}
      <h3>Отличия в карточках</h3>
      {(() => {
        const changes = revisionChanges(preview.source, preview.target, names);
        return changes.length ? <div className="merge-table"><table>
          <thead><tr><th>Поле</th><th>{preview.source.code} · в архив</th><th>{preview.target.code} · останется</th></tr></thead>
          <tbody>{changes.map(change => <tr key={change.path}><th scope="row">{change.label}</th><td>{change.from}</td><td>{change.to}</td></tr>)}</tbody>
        </table></div> : <p>Различий в данных нет.</p>;
      })()}
      <h3>Связи архивируемой записи</h3>
      <dl className="stock-facts">{Object.entries(preview.transfers).map(([key, count]) => count === null ? null :
        <div key={key}><dt>{transferLabels[key]}</dt><dd>{count}</dd></div>)}</dl>
      <p className="muted">Числа рассчитаны по доступным вам связям. Уже существующие связи с образами сохранятся в одном экземпляре.</p>
      <label className="merge-confirm"><input type="checkbox" checked={confirmed} disabled={busy}
        onChange={event => setConfirmed(event.target.checked)} /> Я проверил, что это одна модель</label>
      <button className="button danger" type="button" disabled={!confirmed || busy}
        onClick={() => void merge()}>{busy ? "Объединяем…" : "Объединить записи"}</button>
    </section>}
  </dialog>;
}
