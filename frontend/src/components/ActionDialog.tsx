"use client";
import { useState } from "react";
import { X } from "lucide-react";
export default function ActionDialog({
  title,
  description,
  action,
  close,
  onConfirm,
}: {
  title: string;
  description: string;
  action: string;
  close: () => void;
  onConfirm: (reason: string) => Promise<void>;
}) {
  const [reason, setReason] = useState(""),
    [busy, setBusy] = useState(false),
    [err, setErr] = useState("");
  return (
    <div className="overlay">
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="action-title"
        className="modal"
      >
        <header>
          <h2 id="action-title">{title}</h2>
          <button aria-label="Закрыть диалог" onClick={close} disabled={busy}>
            <X />
          </button>
        </header>
        <p>{description}</p>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setErr("");
            try {
              await onConfirm(reason);
              close();
            } catch (e: any) {
              setErr(e.message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <label className="field" htmlFor="action-reason">
            Причина
            <textarea
              id="action-reason"
              aria-label="Причина"
              required
              maxLength={1000}
              rows={4}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Опишите причину. Она сохранится вместе с решением."
            />
          </label>
          {err && (
            <p role="alert" className="notice error">
              {err}
            </p>
          )}
          <div className="form-actions">
            <button
              type="button"
              className="button"
              onClick={close}
              disabled={busy}
            >
              Отмена
            </button>
            <button type="submit" className="button dark" disabled={busy}>
              {busy ? "Сохраняем…" : action}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
