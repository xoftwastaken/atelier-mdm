"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { api, Row } from "@/lib/api";

type RowIssue = { row: number; error: string };
export type ImportResult = {
  valid: number;
  errors: RowIssue[];
  committed: boolean;
  preview?: string;
  created?: number;
  updated?: number;
  unchanged?: number;
};

function downloadIssues(issues: RowIssue[]) {
  const csv = ["Строка,Ошибка", ...issues.map(issue => `${issue.row},"${issue.error.replaceAll('"', '""')}"`)].join("\r\n");
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "atelier-import-errors.csv";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function CatalogImport({ endpoint, collections, onClose, onImported }: {
  endpoint: string;
  collections: Row[];
  onClose: () => void;
  onImported: (result: ImportResult) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [file, setFile] = useState<File>();
  const [useSource, setUseSource] = useState(false);
  const [source, setSource] = useState("");
  const [collection, setCollection] = useState(collections.length === 1 ? collections[0].id : "");
  const [result, setResult] = useState<ImportResult>();
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  function reset() {
    setResult(undefined);
    setProblem("");
  }

  const hasChanges = !useSource || Boolean((result?.created || 0) + (result?.updated || 0));
  const ready = Boolean(result?.valid && !result.errors.length && hasChanges);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !collection || busy) return;
    const body = new FormData();
    body.set("file", file);
    body.set("collection", collection);
    body.set("commit", String(ready));
    if (useSource) body.set("source", source.trim());
    if (ready && result?.preview) body.set("preview", result.preview);
    setBusy(true);
    setProblem("");
    try {
      const report: ImportResult = await api(endpoint, "POST", body);
      if (report.committed) onImported(report);
      else setResult(report);
    } catch (error) {
      setResult(undefined);
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <dialog ref={dialog} className="stock-card modal merge-review" aria-labelledby="catalog-import-title"
    onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
    <header>
      <h2 id="catalog-import-title">Загрузить модели из CSV</h2>
      <button type="button" disabled={busy} onClick={onClose} aria-label="Закрыть"><X size={22} /></button>
    </header>
    <p>CSV в UTF-8, столбцы <code>code</code> и <code>title</code>, до 1000 записей.</p>
    <form onSubmit={submit}>
      <label className="merge-confirm">
        <input type="checkbox" checked={useSource} disabled={busy}
          onChange={event => { setUseSource(event.target.checked); reset(); }} />
        Обновлять модели из того же источника
      </label>
      {useSource && <label className="field">Название источника
        <input required maxLength={80} placeholder="Например, каталог поставщика" value={source} disabled={busy}
          onChange={event => { setSource(event.target.value); reset(); }} />
        <small>Добавьте столбец <code>external_id</code>. При следующей загрузке укажите то же название источника. Можно обновить название модели, её мастер-код сохраняется.</small>
      </label>}
      <div className="merge-fields">
        <label>Коллекция<select required value={collection} disabled={busy}
          onChange={event => { setCollection(event.target.value); reset(); }}>
          <option value="">Выберите коллекцию</option>
          {collections.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
        <label>CSV-файл<input type="file" required accept=".csv,text/csv" disabled={busy}
          onChange={event => { setFile(event.target.files?.[0]); reset(); }} /></label>
      </div>
      {problem && <p className="notice error" role="alert">{problem}</p>}
      {result && <p role="status">{useSource
        ? `Новых: ${result.created}. С новым названием: ${result.updated}. Без изменений: ${result.unchanged}.`
        : `Готовы к загрузке: ${result.valid}.`} Строк с ошибками: {result.errors.length}.</p>}
      {Boolean(result?.errors.length) && <div className="merge-table csv-errors">
        <table>
          <thead><tr><th scope="col">Строка CSV</th><th scope="col">Что исправить</th></tr></thead>
          <tbody>{result?.errors.map(issue => <tr key={issue.row}>
            <td>{issue.row}</td><td>{issue.error}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      <div className="stock-actions">
        {result && result.errors.length > 0 &&
          <button type="button" className="button" onClick={() => downloadIssues(result.errors)}>Скачать отчёт об ошибках</button>}
        <button type="submit" className="button dark" disabled={busy || !file || !collection || (useSource && !source.trim())}>
          {busy ? "Обрабатываем…" : ready ? useSource ? "Применить изменения" : "Создать черновики" : "Проверить файл"}
        </button>
      </div>
    </form>
  </dialog>;
}
