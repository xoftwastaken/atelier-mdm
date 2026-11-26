"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { api, ApiError, date } from "@/lib/api";

type Thread = { id: string; organization: string; name: string; preview: string; unread: boolean; closed: boolean };
type Message = { id: string; from_house: boolean; text: string; created_at: string };
type InboxResult = { results: Thread[]; next: string | null };
type Timeline = { messages: Message[]; before: string | null; closed: boolean };
const emptyTimeline: Timeline = { messages: [], before: null, closed: false };
type InboxScope = { kind: "personal"; target: string } | { kind: "house"; org: string };

function combine(older: Message[], newer: Message[]) {
  return Array.from(new Map([...older, ...newer].map(message => [message.id, message])).values())
    .sort((left, right) => left.created_at.localeCompare(right.created_at) || left.id.localeCompare(right.id));
}

export default function MessageInbox({ scope }: { scope: InboxScope }) {
  const house = scope.kind === "house";
  const target = scope.kind === "personal" ? scope.target : "";
  const base = scope.kind === "house" ? `/api/orgs/${scope.org}/messages/` : "/api/messages/";
  const [auth, setAuth] = useState<"loading" | "signed-in" | "guest">(house ? "signed-in" : "loading");
  const [loading, setLoading] = useState(true);
  const [blocked, setBlocked] = useState(false);
  const [threads, setThreads] = useState<Thread[]>([]);
  const [nextPage, setNextPage] = useState<number | null>(1);
  const [active, setActive] = useState<Thread | null>(null);
  const [targetName, setTargetName] = useState("");
  const [composing, setComposing] = useState(Boolean(target));
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (house) return;
    let current = true;
    api("/api/session/").then(
      session => { if (current) setAuth(session.user ? "signed-in" : "guest"); },
      problem => { if (current) setError(problem.message); },
    );
    return () => { current = false; };
  }, [house]);

  useEffect(() => {
    if (auth !== "signed-in" || blocked) return;
    let current = true;
    async function load() {
      try {
        const data: InboxResult = await api(base);
        if (!current) return;
        setThreads(rows => [...data.results, ...rows.filter(row => !data.results.some(item => item.id === row.id))]);
        setNextPage(page => page === 1 ? data.next ? 2 : null : page);
      } catch (problem) {
        if (!current) return;
        if (problem instanceof ApiError && [403, 404].includes(problem.status)) {
          setBlocked(true);
          setError(house ? "У вас больше нет доступа к входящим этого модного дома." : problem.message);
        } else {
          setError((problem as Error).message);
        }
      } finally {
        if (current) setLoading(false);
      }
    }
    void load();
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, 10000);
    return () => { current = false; window.clearInterval(timer); };
  }, [auth, base, blocked, house, refresh]);

  useEffect(() => {
    if (!composing || auth !== "signed-in") return;
    let current = true;
    api(`/api/public/organizations/${target}/`).then(
      house => { if (current) setTargetName(house.name); },
      problem => { if (current) setError(problem.message); },
    );
    return () => { current = false; };
  }, [auth, composing, target]);

  async function loadMore() {
    if (!nextPage || nextPage === 1) return;
    try {
      const data: InboxResult = await api(base + "?page=" + nextPage);
      setThreads(rows => [...rows, ...data.results.filter(row => !rows.some(item => row.id === item.id))]);
      setNextPage(data.next ? nextPage + 1 : null);
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  const startFor = threads.find(row => row.organization === target);
  const chosen = composing ? startFor || null : active;
  const hasChat = Boolean(chosen || (composing && targetName));
  const hasThreads = threads.length > 0;
  return (
    <div className="message-inbox">
      {error && <p className="notice error" role="alert">{error}</p>}
      {(auth === "loading" || (auth === "signed-in" && loading)) && !error && <p role="status">Загружаем сообщения…</p>}
      {auth === "guest" && <a className="button dark"
        href={"/accounts/login/?next=" + encodeURIComponent(target ? "/messages?" + new URLSearchParams({ to: target }) : "/messages")}>
        Войти, чтобы открыть сообщения
      </a>}
      {auth === "signed-in" && !loading && !blocked && !hasThreads && !hasChat && !error &&
        <section className="empty">
          <h2>Пока нет диалогов</h2>
          <p>{house ? "Здесь появятся сообщения, которые посетители отправят вашему модному дому." : "Чтобы начать диалог, нажмите «Написать» на странице модного дома."}</p>
        </section>}
      {auth === "signed-in" && !loading && !blocked && (hasThreads || hasChat) &&
        <div className={`inbox-grid${hasChat ? " inbox-open" : ""}${hasThreads ? "" : " inbox-only-chat"}`}>
        {hasThreads &&
        <section className="inbox-list" aria-label="Диалоги">
          <h2>Диалоги</h2>
          {threads.map(thread => <button key={thread.id} type="button"
            aria-pressed={chosen?.id === thread.id}
            onClick={() => { setActive(thread); setComposing(false); }}>
            <strong>{thread.name}</strong>
            {thread.unread && <span className="inbox-unread">Новое</span>}
            {thread.closed && <span className="inbox-unread">Закрыт</span>}
            <small>{thread.preview}</small>
          </button>)}
          {nextPage !== null && nextPage > 1 && <button type="button" className="button" onClick={() => void loadMore()}>Ещё диалоги</button>}
        </section>}
        {hasChat ? <Chat
          key={chosen?.id || target}
          base={base} thread={chosen} title={chosen?.name || targetName} target={target}
          fromHouse={house}
          onBack={hasThreads ? () => { setActive(null); setComposing(false); } : undefined}
          onSent={(id, text) => {
            setThreads(rows => rows.map(row => row.id === id ? { ...row, preview: text } : row));
            if (!chosen) {
              setActive({ id, organization: target, name: targetName, preview: text, unread: false, closed: false });
              setComposing(false);
            }
            setRefresh(value => value + 1);
          }}
          onStatus={() => setRefresh(value => value + 1)}
          onRead={id => setThreads(rows => rows.map(row => row.id === id ? { ...row, unread: false } : row))}
        /> : <section className="inbox-chat inbox-placeholder"><p>Выберите диалог, чтобы открыть переписку.</p></section>}
      </div>}
    </div>
  );
}

function Chat({ base, thread, title, target, fromHouse, onBack, onSent, onStatus, onRead }: {
  base: string;
  thread: Thread | null;
  title: string;
  target: string;
  fromHouse: boolean;
  onBack?: () => void;
  onSent: (id: string, text: string) => void;
  onStatus: () => void;
  onRead: (id: string) => void;
}) {
  const [timeline, setTimeline] = useState<Timeline>(emptyTimeline);
  const [loading, setLoading] = useState(Boolean(thread));
  const [error, setError] = useState("");
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [olderBusy, setOlderBusy] = useState(false);
  const [statusBusy, setStatusBusy] = useState(false);
  const statusRevision = useRef(0);
  const sent = useRef<{ text: string; id: string } | null>(null);
  const seen = useRef("");
  const view = useRef<HTMLDivElement>(null);
  const id = thread?.id;
  const endpoint = id ? base + id + "/" : base;

  useEffect(() => {
    if (!id) return;
    let current = true;
    let first = true;
    let pending = false;
    async function load() {
      if (pending) return;
      pending = true;
      const revision = statusRevision.current;
      try {
        const data: Timeline = await api(endpoint);
        if (!current) return;
        const initial = first;
        first = false;
        setTimeline(previous => ({
          messages: combine(previous.messages, data.messages),
          before: initial ? data.before : previous.before,
          closed: revision === statusRevision.current ? data.closed : previous.closed,
        }));
      } catch (problem) {
        if (current) setError((problem as Error).message);
      } finally {
        pending = false;
        if (current) setLoading(false);
      }
    }
    void load();
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, 5000);
    return () => { current = false; window.clearInterval(timer); };
  }, [endpoint, id]);

  const last = timeline.messages.at(-1)?.id;
  const latestIncoming = timeline.messages.findLast(message => message.from_house !== fromHouse)?.id;
  useEffect(() => {
    const element = view.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [last]);
  useEffect(() => {
    if (!id || !latestIncoming || seen.current === latestIncoming || document.hidden) return;
    seen.current = latestIncoming;
    void api(endpoint + "read/", "POST", { message: latestIncoming })
      .then(() => onRead(id))
      .catch(() => { seen.current = ""; });
  }, [id, endpoint, latestIncoming, onRead]);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || sending || timeline.closed || statusBusy) return;
    if (sent.current?.text !== text) sent.current = { text, id: crypto.randomUUID() };
    setError("");
    setSending(true);
    try {
      const result = await api(endpoint, "POST", { text, client_id: sent.current.id, ...(id ? {} : { organization: target }) });
      if (id) setTimeline(previous => ({ ...previous, messages: combine(previous.messages, [result.message]) }));
      onSent(result.id, result.message.text);
      setDraft("");
      sent.current = null;
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setSending(false);
    }
  }

  async function loadEarlier() {
    if (!timeline.before || olderBusy) return;
    setOlderBusy(true);
    try {
      const data: Timeline = await api(endpoint + "?before=" + timeline.before);
      setTimeline(previous => ({ ...previous, messages: combine(data.messages, previous.messages), before: data.before }));
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setOlderBusy(false);
    }
  }

  async function toggleStatus() {
    setStatusBusy(true);
    setError("");
    try {
      const result = await api(endpoint + "status/", "POST", { closed: !timeline.closed });
      statusRevision.current += 1;
      setTimeline(previous => ({ ...previous, closed: result.closed }));
      onStatus();
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setStatusBusy(false);
    }
  }

  return <section className="inbox-chat" aria-label={title}>
    {onBack && <button type="button" className="button inbox-back" onClick={onBack}>К диалогам</button>}
    <div className="inbox-chat-heading">
      <h2>{title}</h2>
      {fromHouse && id && !loading && <button type="button" className="button"
        disabled={statusBusy || sending} onClick={() => void toggleStatus()}>
        {timeline.closed ? "Открыть диалог снова" : "Закрыть диалог"}
      </button>}
    </div>
    <div className="inbox-history" ref={view}>
      {loading && <p role="status">Загружаем переписку…</p>}
      {!loading && !timeline.messages.length && !error && <p>Напишите первое сообщение.</p>}
      {timeline.before && <button type="button" className="button" disabled={olderBusy} onClick={() => void loadEarlier()}>Показать более ранние сообщения</button>}
      <ol aria-label="Переписка">
        {timeline.messages.map(message => <li key={message.id}
          className={message.from_house === fromHouse ? "message-outgoing" : ""}>
          <p>{message.text}</p><small>{date(message.created_at)}</small>
        </li>)}
      </ol>
    </div>
    {error && <p className="notice error" role="alert">{error}</p>}
    {timeline.closed ? <p role="status" className="notice">Диалог закрыт. Модный дом может открыть его снова.</p> :
    <form onSubmit={send} className="inbox-compose">
      <label htmlFor="direct-message">Сообщение</label>
      <textarea id="direct-message" rows={3} maxLength={2000} value={draft}
        onChange={event => setDraft(event.target.value)} disabled={sending} required />
      <button type="submit" className="button dark" disabled={!draft.trim() || sending || statusBusy || loading}>{sending ? "Отправляем…" : "Отправить"}</button>
    </form>}
  </section>;
}
