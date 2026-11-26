"use client";

import { useEffect, useState } from "react";
import { api, date, Row } from "@/lib/api";

const eventLabels: Record<string, string> = {
  "role.created": "Роль создана",
  "role.updated": "Роль изменена",
  "role.deleted": "Роль удалена",
  "assignment.created": "Роль назначена",
  "assignment.revoked": "Роль снята",
  "assignment.deleted": "Роль снята",
  "membership.updated": "Доступ участника изменён",
  "invitation.created": "Приглашение создано",
  "invitation.accepted": "Приглашение принято",
  "invitation.revoked": "Приглашение отозвано",
  "access.denied": "Отказ в доступе",
  "item.created": "Модель создана",
  "item.edited": "Модель изменена",
  "item.submit": "Модель отправлена на проверку",
  "item.approve": "Модель утверждена",
  "item.reject": "Модель возвращена на доработку",
  "publication.updated": "Публикация обновлена",
};

const changeLabels: Record<string, string> = {
  label: "Название роли",
  permissions: "Полномочия",
  clearance: "Допуск",
  active: "Участие",
  external: "Тип участника",
  expires_at: "Срок доступа",
};

function changeValue(key: string, value: unknown, permissions: Record<string, string>): string {
  if (key === "permissions" && Array.isArray(value))
    return value.map(code => permissions[code] || code).join(", ") || "Нет полномочий";
  if (key === "clearance" && typeof value === "number")
    return ["Публичный", "Внутренний", "Конфиденциальный"][value] || String(value);
  if (key === "active") return value ? "Действует" : "Приостановлено";
  if (key === "external") return value ? "Внешний" : "Внутренний";
  if (key === "expires_at") return typeof value === "string" ? date(value) : "Бессрочно";
  return typeof value === "string" ? value : "—";
}

export default function AuditLog({ base, permissions }: { base: string; permissions: Record<string, string> }) {
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState("all");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<Row | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    const params = new URLSearchParams({ q: query, group, page: String(page) });
    api(base + "audit/?" + params).then(
      data => { if (active) setResult(data); },
      err => { if (active) setError(err.message); },
    );
    return () => { active = false; };
  }, [base, group, page, query, retry]);

  function update(filters: () => void) {
    setResult(null);
    setError("");
    filters();
    setRetry(value => value + 1);
  }

  return (
    <section aria-label="События аудита">
      <form className="audit-filters" onSubmit={event => {
        event.preventDefault();
        update(() => { setQuery(input.trim()); setPage(1); });
      }}>
        <label className="field">Поиск по журналу
          <input value={input} onChange={event => setInput(event.target.value)}
            placeholder="Сотрудник, роль или идентификатор" maxLength={100} />
        </label>
        <label className="field">Тип события
          <select value={group} onChange={event => {
            const group = event.target.value;
            update(() => { setGroup(group); setPage(1); });
          }}>
            <option value="all">Все события</option>
            <option value="access">Роли и доступ</option>
          </select>
        </label>
        <button className="button dark">Найти</button>
      </form>
      {error ? <div className="notice error" role="alert">
        {error}
        <button className="button small" onClick={() => update(() => {})}>Повторить загрузку</button>
      </div> : !result ? <p className="empty compact" role="status">Загружаем события…</p>
        : !result.results.length ? <p className="empty compact">По этим условиям событий нет.</p>
        : <>
          <div className="table-scroll">
            <table className="audit-table">
              <thead><tr><th scope="col">Событие</th><th scope="col">Кто выполнил</th>
                <th scope="col">Кого или чего касается</th><th scope="col">Когда</th></tr></thead>
              <tbody>{result.results.map((event: Row) => {
                const detail = event.detail || {};
                const role = typeof detail.role === "object" ? detail.role : null;
                return <tr key={event.id}>
                  <td><strong>{eventLabels[event.action] || event.action}</strong></td>
                  <td>{detail.actor?.label || event.actor__display_name || event.actor__username || "Система"}</td>
                  <td>
                    {detail.target?.label && <strong>{detail.target.label}</strong>}
                    {role && <div>{role.label} · {role.collection || "Вся организация"}</div>}
                    {!role && !detail.target?.label && <span>{event.object_type}</span>}
                    <details>
                      <summary>Подробнее</summary>
                      {Object.entries(detail.changes || {}).map(([key, change]) => {
                        const values = change as Row;
                        return <div key={key} className="audit-change">
                          <strong>{changeLabels[key] || key}</strong>
                          <span>Было: {changeValue(key, values.before, permissions)}</span>
                          <span>Стало: {changeValue(key, values.after, permissions)}</span>
                        </div>;
                      })}
                      {role?.permissions && !detail.changes?.permissions && (
                        <div className="audit-change">{changeValue("permissions", role.permissions, permissions)}</div>
                      )}
                      <small className="audit-change">Объект <code>{event.object_id}</code></small>
                      {!role && !detail.target && Object.keys(detail).length > 0 && (
                        <code className="wrap">{JSON.stringify(detail)}</code>
                      )}
                    </details>
                  </td>
                  <td>{date(event.created_at)}</td>
                </tr>;
              })}</tbody>
            </table>
          </div>
          <nav className="pagination" aria-label="Страницы журнала">
            <button className="button" disabled={!result.previous}
              onClick={() => update(() => setPage(value => value - 1))}>Назад</button>
            <span>Страница {page} · {result.count} событий</span>
            <button className="button" disabled={!result.next}
              onClick={() => update(() => setPage(value => value + 1))}>Далее</button>
          </nav>
        </>}
    </section>
  );
}
