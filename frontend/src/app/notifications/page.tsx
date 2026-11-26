"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { Bell, Check, CheckCheck } from "lucide-react";
import PublicHeader from "@/components/PublicHeader";
import { api, Row, date } from "@/lib/api";
export default function Notifications() {
  const [rows, setRows] = useState<Row[] | null>(null),
    [err, setErr] = useState(""),
    [unreadOnly, setUnreadOnly] = useState(false),
    [unread, setUnread] = useState(0),
    [busy, setBusy] = useState(false),
    [loading, setLoading] = useState(true),
    [revision, setRevision] = useState(0);
  useEffect(() => {
    let current = true;
    setLoading(true);
    setErr("");
    fetch(`/api/notifications/${unreadOnly ? "?unread=1" : ""}`, {
      credentials: "same-origin",
      cache: "no-store",
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("Не удалось загрузить уведомления. Проверьте, выполнен ли вход в аккаунт.");
        const data = await response.json();
        if (current) {
          setRows(data);
          setUnread(Number(response.headers.get("X-Unread-Count")) || 0);
        }
      })
      .catch((e) => { if (current) setErr(e.message); })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [unreadOnly, revision]);
  async function markRead(id?: string) {
    setBusy(true);
    setErr("");
    try {
      await api("/api/notifications/", "POST", id ? { id } : { all: true });
      setRevision((value) => value + 1);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PublicHeader />
      <main className="feed-main" id="main-content">
        <header className="feed-heading">
          <h1>Уведомления</h1>
          <p>Новые публикации в коллекциях, на которые вы подписаны, и события вашего аккаунта.</p>
        </header>
        <div className="feed-filters">
          <div className="segmented" aria-label="Фильтр уведомлений">
            <button className={!unreadOnly ? "selected" : ""} aria-pressed={!unreadOnly} disabled={busy} onClick={() => setUnreadOnly(false)}>Все</button>
            <button className={unreadOnly ? "selected" : ""} aria-pressed={unreadOnly} disabled={busy} onClick={() => setUnreadOnly(true)}>Непрочитанные{unread > 0 && ` · ${unread}`}</button>
          </div>
          <button className="text-link" disabled={busy || loading || !unread} onClick={() => markRead()}>
            <CheckCheck size={18} aria-hidden="true" /> Прочитать все
          </button>
        </div>
        {err && (
          <p className="notice error" role="alert">
            {err}
          </p>
        )}
        {loading && !err ? (
          <p role="status">Загрузка…</p>
        ) : rows?.length ? (
          <section className="surface notification-list">
            {rows.map((r) => (
              <article key={r.id} className={r.read ? "read" : "unread"}>
                <Bell size={22} />
                <div>
                  {r.publication_id ? (
                    <Link href={`/catalog/${r.publication_id}`}>{r.text}</Link>
                  ) : (
                    <p>{r.text}</p>
                  )}
                  <small>{date(r.created_at)}</small>
                </div>
                {!r.read && (
                  <button
                    className="icon-button"
                    aria-label="Отметить прочитанным"
                    disabled={busy || loading}
                    onClick={() => markRead(r.id)}
                  >
                    <Check size={20} />
                  </button>
                )}
              </article>
            ))}
          </section>
        ) : (
          !err && (
            <section className="empty feed-empty">
              <Bell size={40} />
              <h2>{unreadOnly ? "Все уведомления прочитаны" : "Новых уведомлений нет"}</h2>
              <p>
                Подпишитесь на коллекцию в карточке понравившегося предмета.
              </p>
              <Link className="button dark" href="/">
                Исследовать коллекции
              </Link>
            </section>
          )
        )}
      </main>
    </>
  );
}
