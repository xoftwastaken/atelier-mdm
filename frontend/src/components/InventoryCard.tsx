"use client";

import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { api, date, labels, Row } from "@/lib/api";

export type StockAction = "issue" | "return" | "reserve" | "move" | "service" | "retire" | "restore";

export function stockActionLabel(action: StockAction, status: string) {
  return {
    issue: "Выдать изделие",
    return: "Принять возврат",
    reserve: "Забронировать на даты",
    move: "Изменить место хранения",
    service: status === "service" ? "Завершить обслуживание" : "Отправить на обслуживание",
    retire: "Списать изделие",
    restore: "Вернуть из списания",
  }[action];
}

const operationLabels: Record<string, string> = {
  issue: "Выдача",
  return: "Возврат",
  move: "Перемещение",
  service: "Изменение обслуживания",
  retire: "Списание",
  restore: "Возврат из списания",
};
const reservationLabels: Record<string, string> = {
  active: "Действует",
  fulfilled: "Изделие выдано по брони",
  cancelled: "Отменена",
  expired: "Срок прошёл",
};

export function InventoryCard({
  instance, base, org, editable, onClose, onAction, onDelete, onRequest,
}: {
  instance: Row;
  base: string;
  org: string;
  editable: boolean;
  onClose: () => void;
  onAction: (action: StockAction, history: Row) => Promise<void>;
  onDelete: () => void;
  onRequest?: () => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [history, setHistory] = useState<Row | null>(null);
  const [historyError, setHistoryError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [startingAction, setStartingAction] = useState(false);
  const [actionError, setActionError] = useState("");
  const status = instance.status;
  const available = status === "available";
  const atStorage = available || status === "service";
  const ready = instance.model_ready !== false;
  const now = Date.now();
  const loan = history?.loans.find((row: Row) => !row.returned_at);
  const upcoming = history?.reservations.filter((row: Row) =>
    row.status === "active" && Date.parse(row.ends_at) > now,
  ) || [];

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  useEffect(() => {
    let active = true;
    setHistoryError("");
    api(base + "instances/" + instance.id + "/history/").then(
      value => { if (active) setHistory(value); },
      error => { if (active) setHistoryError(error.message); },
    );
    return () => { active = false; };
  }, [base, instance.id, attempt]);

  async function start(action: StockAction) {
    if (startingAction || (action === "issue" && !history)) return;
    setStartingAction(true);
    setActionError("");
    try {
      await onAction(action, history || {});
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Не удалось открыть форму.");
    } finally {
      setStartingAction(false);
    }
  }

  function actionButton(action: StockAction, primary = false) {
    return <button className={`button ${primary ? "dark" : ""}`} type="button"
      disabled={startingAction || (action === "issue" && !history)}
      onClick={() => void start(action)}>
      {stockActionLabel(action, status)}
    </button>;
  }

  return (
    <dialog ref={dialog} className="stock-card modal" aria-labelledby="stock-card-title"
      onCancel={event => { event.preventDefault(); if (!startingAction) onClose(); }}>
      <header>
        <div>
          <p className="muted">Инвентарный номер {instance.inventory_no}</p>
          <h2 id="stock-card-title">{instance.item_title || instance.inventory_no}</h2>
        </div>
        <button type="button" onClick={onClose} aria-label="Закрыть карточку" disabled={startingAction}><X size={22} /></button>
      </header>
      <dl className="stock-facts">
        <div><dt>Статус</dt><dd>{labels[status] || status}</dd></div>
        <div><dt>Размер</dt><dd>{instance.size || "Не указан"}</dd></div>
        <div><dt>Где хранится</dt><dd>{status === "issued" ? "У получателя" : instance.location_name || "Место не указано"}</dd></div>
        <div><dt>Состояние изделия</dt><dd>{instance.condition_name || "Не указано"}</dd></div>
      </dl>
      {loan && <section className="stock-context">
        <h3>{history?.can_manage ? "Кому выдано" : "Изделие выдано"}</h3>
        <p>{history?.can_manage && `${loan.recipient} · `}Вернуть до {date(loan.due_at)}</p>
        {history?.can_manage && <p>{loan.purpose}</p>}
      </section>}
      {upcoming.length > 0 && <section className="stock-context">
        <h3>{history?.can_manage ? "Действующие и предстоящие брони" : "Занятые даты"}</h3>
        <ul>{[...upcoming].reverse().map((row: Row) => (
          <li key={row.id}>{history?.can_manage && `${row.user__display_name || row.user__username} · `}{date(row.starts_at)} — {date(row.ends_at)}</li>
        ))}</ul>
      </section>}
      {historyError ? <div className="notice error" role="alert">
        Историю и брони загрузить не удалось.
        <button type="button" className="button" onClick={() => setAttempt(value => value + 1)}>Повторить загрузку</button>
      </div> : !history && <p role="status">Загружаем выдачи и брони…</p>}
      <div className="stock-actions">
        {editable && available && ready && actionButton("issue", true)}
        {editable && status === "issued" && actionButton("return", true)}
        {editable && available && actionButton("reserve", !ready)}
        {onRequest && (available || status === "issued") && (
          <button type="button" className="button dark" disabled={startingAction} onClick={async () => {
            setStartingAction(true);
            setActionError("");
            try {
              await onRequest();
            } catch (error) {
              setActionError(error instanceof Error ? error.message : "Не удалось открыть заявку.");
            } finally {
              setStartingAction(false);
            }
          }}>Подать заявку</button>
        )}
        <a className="button" href={`/label/${instance.id}?org=${org}`} target="_blank" rel="noreferrer">Открыть QR-этикетку</a>
      </div>
      {editable && available && !ready && <p className="muted">Выдача станет доступна после утверждения модели, если модель находится в каталоге.</p>}
      {editable && (atStorage || status === "retired") && <details className="stock-disclosure">
        <summary>Другие действия</summary>
        <div className="stock-actions">
          {atStorage && actionButton("move")}
          {atStorage && actionButton("service")}
          {atStorage && history && upcoming.length === 0 && actionButton("retire")}
          {status === "retired" && actionButton("restore")}
          {available && history && !history.operations.length && !history.loans.length && !history.reservations.length &&
            <button type="button" className="button danger-text" disabled={startingAction} onClick={onDelete}>Удалить из учёта</button>}
        </div>
        {atStorage && upcoming.length > 0 && <p className="muted">Списание доступно после окончания действующих броней.</p>}
      </details>}
      {actionError && <p className="notice error" role="alert">{actionError}</p>}
      {history?.can_manage && <details className="stock-disclosure">
        <summary>История изделия</summary>
        {!history.operations.length && !history.loans.length && !history.reservations.length &&
          <p className="muted">С изделием пока не проводили операций.</p>}
        {history.operations.length > 0 && <>
          <h3>Операции</h3>
          <ul>{history.operations.map((row: Row) => (
            <li key={row.id}>{operationLabels[row.kind] || row.kind} · {date(row.created_at)}</li>
          ))}</ul>
        </>}
        {history.loans.length > 0 && <>
          <h3>Выдачи</h3>
          <ul>{history.loans.map((row: Row) => (
            <li key={row.id}>{row.recipient} · {row.purpose}<br />
              {row.returned_at ? `Возвращено ${date(row.returned_at)}` : `Вернуть до ${date(row.due_at)}`}
            </li>
          ))}</ul>
        </>}
        {history.reservations.length > 0 && <>
          <h3>Брони</h3>
          <ul>{history.reservations.map((row: Row) => (
            <li key={row.id}>{row.user__display_name || row.user__username} · {date(row.starts_at)} — {date(row.ends_at)}<br />
              {row.status === "active" && Date.parse(row.ends_at) <= now ? "Срок прошёл" : reservationLabels[row.status] || row.status}
            </li>
          ))}</ul>
        </>}
      </details>}
    </dialog>
  );
}
