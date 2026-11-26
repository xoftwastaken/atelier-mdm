"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ShieldCheck,
  Images,
  MessageSquare,
  Users,
  Building2,
  History,
  LayoutDashboard,
  ArrowLeft,
  Search,
  Menu,
  X,
  Flag,
  EyeOff,
  Check,
  UserX,
} from "lucide-react";
import { api, Row, date } from "@/lib/api";
import ActionDialog from "@/components/ActionDialog";
const titles: Record<string, string> = {
  overview: "Обзор платформы",
  publications: "Публикации",
  comments: "Комментарии",
  users: "Пользователи",
  applications: "Заявки организаций",
  events: "Журнал решений",
};
const actionLabels: Record<string, string> = {
  hide: "Скрыть",
  restore: "Восстановить",
  dismiss: "Отклонить жалобы",
  ban: "Заблокировать",
  unban: "Разблокировать",
  approve: "Одобрить заявку",
  reject: "Отклонить заявку",
};
export default function Platform() {
  const [session, setSession] = useState<Row | null>(null),
    [tab, setTab] = useState("overview"),
    [rows, setRows] = useState<Row[]>([]),
    [metrics, setMetrics] = useState<Row>({}),
    [q, setQ] = useState(""),
    [status, setStatus] = useState(""),
    [page, setPage] = useState(1),
    [count, setCount] = useState(0),
    [err, setErr] = useState(""),
    [notice, setNotice] = useState(""),
    [loading, setLoading] = useState(true),
    [dialog, setDialog] = useState<Row | null>(null),
    [mobile, setMobile] = useState(false),
    [reload, setReload] = useState(0);
  useEffect(() => {
    api("/api/session/")
      .then(setSession)
      .catch((e) => setErr(e.message));
  }, []);
  const caps: string[] = session?.user?.platform_permissions || [];
  const nav = [
    { id: "overview", label: "Обзор", icon: LayoutDashboard, cap: "" },
    {
      id: "publications",
      label: "Публикации",
      icon: Images,
      cap: "moderate_platform",
    },
    {
      id: "comments",
      label: "Комментарии",
      icon: MessageSquare,
      cap: "moderate_platform",
    },
    {
      id: "users",
      label: "Пользователи",
      icon: Users,
      cap: "manage_platform_users",
    },
    {
      id: "applications",
      label: "Заявки организаций",
      icon: Building2,
      cap: "review_organizations",
    },
    { id: "events", label: "Журнал решений", icon: History, cap: "" },
  ].filter((n) => !n.cap || caps.includes(n.cap));
  useEffect(() => {
    if (!session || !caps.length) {
      setLoading(false);
      return;
    }
    let dead = false;
    setLoading(true);
    setErr("");
    const t = setTimeout(async () => {
      try {
        if (tab === "overview") {
          const d = await api("/api/platform/overview/");
          if (!dead) setMetrics(d);
        } else {
          const d = await api(
            tab === "applications"
              ? "/api/applications/"
              : `/api/platform/${tab}/?q=${encodeURIComponent(q)}&status=${status}&page=${page}`,
          );
          if (!dead) {
            setRows(Array.isArray(d) ? d : d.results);
            setCount(d.count || d.length || 0);
          }
        }
      } catch (e: any) {
        if (!dead) setErr(e.message);
      } finally {
        if (!dead) setLoading(false);
      }
    }, 200);
    return () => {
      dead = true;
      clearTimeout(t);
    };
  }, [session, tab, q, status, page, reload]);
  function action(row: Row, a: string) {
    setDialog({ row, action: a, tab });
  }
  async function confirm(reason: string) {
    if (!dialog) return;
    const { row, action: a, tab: t } = dialog;
    if (t === "applications")
      await api(`/api/applications/${row.id}/review/`, "POST", {
        decision: a,
        note: reason,
      });
    else
      await api(`/api/platform/${t}/${row.id}/action/`, "POST", {
        action: a,
        reason,
      });
    setNotice("Решение сохранено в журнале.");
    setReload((x) => x + 1);
  }
  if (!session)
    return <main className="empty">{err || "Проверяем доступ…"}</main>;
  if (!caps.length)
    return (
      <main className="empty">
        <ShieldCheck size={40} />
        <h1>Нет доступа к управлению сайтом</h1>
        <p>Эта панель доступна только назначенным сотрудникам платформы.</p>
        <Link className="button dark" href="/">
          Вернуться к коллекциям
        </Link>
      </main>
    );
  return (
    <div className="workspace platform-workspace">
      <aside
        className={`sidebar ${mobile ? "open" : ""}`}
        role={mobile ? "dialog" : undefined}
        aria-modal={mobile || undefined}
        aria-label="Навигация панели"
      >
        {mobile && (
          <button
            className="menu-close icon-button"
            aria-label="Закрыть меню"
            onClick={() => setMobile(false)}
          >
            <X />
          </button>
        )}
        <Link href="/" className="community-brand">
          <span className="brand-symbol">a</span>
          <strong>atelier.</strong>
        </Link>
        <p className="panel-purpose">
          <ShieldCheck size={18} /> Управление сайтом
        </p>
        <nav>
          {nav.map((n) => (
            <button
              key={n.id}
              className={tab === n.id ? "active" : ""}
              onClick={() => {
                setTab(n.id);
                setQ("");
                setStatus("");
                setPage(1);
                setMobile(false);
                setRows([]);
              }}
            >
              <n.icon size={21} />
              {n.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <Link href="/">
            <ArrowLeft size={18} /> Смотреть коллекции
          </Link>
          <Link href="/account">Настройки аккаунта</Link>
        </div>
      </aside>
      <div className="workspace-body">
        <header className="workspace-header">
          <button
            className="mobile-menu icon-button"
            aria-label="Открыть меню управления"
            onClick={() => setMobile(!mobile)}
          >
            <Menu />
          </button>
          <span>Управление сайтом</span>
          <Link href="/account">{session.user.name}</Link>
        </header>
        <main className="workspace-main" id="main-content">
          <div className="workspace-title">
            <div>
              <h1>{titles[tab]}</h1>
              <p>
                {tab === "overview"
                  ? "Очереди проверки и состояние сообщества."
                  : tab === "publications"
                    ? "Скрытие убирает публикацию и её файлы из публичного доступа, сохраняя данные для проверки."
                    : tab === "users"
                      ? "Блокировка закрывает вход и скрывает публикации и комментарии пользователя."
                      : tab === "comments"
                        ? "Проверяйте жалобы и скрывайте нарушающие правила комментарии."
                        : tab === "events"
                          ? "Кто принял решение, над каким объектом и по какой причине."
                          : "Проверка организаций перед открытием публикаций."}
              </p>
            </div>
          </div>
          {err && (
            <div className="notice error" role="alert">
              {err}
            </div>
          )}
          {notice && (
            <div className="notice success" role="status">
              {notice}
              <button
                className="icon-button"
                aria-label="Закрыть сообщение"
                onClick={() => setNotice("")}
              >
                <X size={18} />
              </button>
            </div>
          )}
          {tab === "overview" ? (
            <>
              <div className="metrics">
                {[
                  ["Публикации", metrics.publications],
                  ["Жалобы на публикации", metrics.publication_reports],
                  ["Жалобы на комментарии", metrics.comment_reports],
                  ["Заявки организаций", metrics.applications],
                ].map(([label, n]) => (
                  <div key={String(label)}>
                    <span>{label}</span>
                    <strong>{loading ? "—" : n}</strong>
                  </div>
                ))}
              </div>
              <section className="surface">
                <h2>Порядок проверки</h2>
                <p>
                  Откройте публикации или комментарии и выберите «С жалобами».
                  Для каждого решения укажите причину. Доступ к внутренним
                  мастер-данным организаций эта панель не открывает.
                </p>
                <div className="row-actions">
                  {caps.includes("moderate_platform") && (
                    <>
                      <button
                        className="button dark"
                        onClick={() => {
                          setTab("publications");
                          setStatus("reported");
                        }}
                      >
                        Проверить публикации
                      </button>
                      <button
                        className="button"
                        onClick={() => {
                          setTab("comments");
                          setStatus("reported");
                        }}
                      >
                        Проверить комментарии
                      </button>
                    </>
                  )}
                </div>
              </section>
            </>
          ) : (
            <>
              <div className="admin-toolbar">
                {!["applications", "events"].includes(tab) && (
                  <>
                    <label className="global-search" htmlFor="admin-search">
                      <Search size={20} />
                      <input
                        id="admin-search"
                        placeholder="Поиск в этом разделе"
                        value={q}
                        onChange={(e) => {
                          setQ(e.target.value);
                          setPage(1);
                        }}
                      />
                    </label>
                    <label className="sr-only" htmlFor="admin-filter">
                      Статус
                    </label>
                    <select
                      id="admin-filter"
                      value={status}
                      onChange={(e) => {
                        setStatus(e.target.value);
                        setPage(1);
                      }}
                    >
                      <option value="">Все</option>
                      {tab === "users" ? (
                        <option value="blocked">Заблокированные</option>
                      ) : (
                        <>
                          <option value="reported">С жалобами</option>
                          <option value="hidden">Скрытые модератором</option>
                        </>
                      )}
                    </select>
                  </>
                )}
              </div>
              {loading ? (
                <div className="empty" role="status">
                  Загружаем данные…
                </div>
              ) : !rows.length ? (
                <section className="empty">
                  <Check size={36} />
                  <h2>Здесь пока нет записей</h2>
                  <p>Новых объектов по выбранным условиям нет.</p>
                  {(q || status) && (
                    <button
                      className="button"
                      onClick={() => {
                        setQ("");
                        setStatus("");
                      }}
                    >
                      Сбросить фильтры
                    </button>
                  )}
                </section>
              ) : (
                <div
                  className={
                    tab === "publications"
                      ? "moderation-grid"
                      : "moderation-list"
                  }
                >
                  {rows.map((r) => (
                    <article key={r.id} className="surface moderation-card">
                      {tab === "publications" ? (
                        <>
                          <div className="moderation-photos">
                            {(r.photos || [r.photo])
                              .filter(Boolean)
                              .map((photo: string) => (
                                <a
                                  key={photo}
                                  href={photo}
                                  target="_blank"
                                  rel="noreferrer"
                                  aria-label="Открыть фото для проверки"
                                >
                                  <img src={photo} alt={r.title} />
                                </a>
                              ))}
                          </div>
                          <h2>{r.title}</h2>
                          <p className="muted">
                            {r.organization} · {r.publisher}
                          </p>
                          <span className="badge">
                            {r.hidden
                              ? "Скрыта модератором"
                              : r.active
                                ? "Опубликована"
                                : "Снята автором"}
                          </span>
                          {r.reason && <p>{r.reason}</p>}
                        </>
                      ) : tab === "comments" ? (
                        <>
                          <div className="moderation-author">
                            <strong>{r.author}</strong>
                            <span className="badge">
                              {r.deleted
                                ? "Удалён автором/организацией"
                                : r.hidden
                                  ? "Скрыт модератором"
                                  : "Опубликован"}
                            </span>
                          </div>
                          <p className="comment-body">{r.text}</p>
                        </>
                      ) : tab === "users" ? (
                        <>
                          <div className="moderation-author">
                            <h2>{r.name}</h2>
                            <span className="badge">
                              {r.active ? "Активен" : "Заблокирован"}
                            </span>
                          </div>
                          <p>{r.email}</p>
                          <p className="muted">
                            @{r.username}
                            {r.protected
                              ? " · Служебный аккаунт защищён от блокировки в панели"
                              : ""}
                          </p>
                        </>
                      ) : tab === "applications" ? (
                        <>
                          <h2>{r.name}</h2>
                          <p>{r.description}</p>
                          <span className="badge">
                            {r.status === "pending"
                              ? "Ожидает проверки"
                              : r.status === "approved"
                                ? "Одобрена"
                                : "Отклонена"}
                          </span>
                          {r.decision_note && <p>{r.decision_note}</p>}
                        </>
                      ) : (
                        <>
                          <div className="moderation-author">
                            <strong>{r.action}</strong>
                            <time>{date(r.created_at)}</time>
                          </div>
                          <p>{r.reason}</p>
                          <p className="muted">
                            {r.actor} · {r.target}
                          </p>
                        </>
                      )}
                      {!!r.reports && (
                        <details className="report-details">
                          <summary>
                            <Flag size={16} /> Жалобы: {r.reports}
                          </summary>
                          {r.report_reasons?.map((v: string, i: number) => (
                            <p key={i}>{v}</p>
                          ))}
                        </details>
                      )}
                      <div className="row-actions">
                        {["publications", "comments"].includes(tab) && (
                          <>
                            <button
                              className={r.hidden ? "button" : "button danger"}
                              onClick={() =>
                                action(r, r.hidden ? "restore" : "hide")
                              }
                            >
                              {r.hidden ? (
                                <Check size={17} />
                              ) : (
                                <EyeOff size={17} />
                              )}{" "}
                              {r.hidden ? "Восстановить" : "Скрыть"}
                            </button>
                            {!!r.reports && (
                              <button
                                className="button"
                                onClick={() => action(r, "dismiss")}
                              >
                                Отклонить жалобы
                              </button>
                            )}
                          </>
                        )}
                        {tab === "users" && !r.protected && (
                          <button
                            className={r.active ? "button danger" : "button"}
                            onClick={() =>
                              action(r, r.active ? "ban" : "unban")
                            }
                          >
                            <UserX size={17} />
                            {r.active ? "Заблокировать" : "Разблокировать"}
                          </button>
                        )}
                        {tab === "applications" && r.status === "pending" && (
                          <>
                            <button
                              className="button dark"
                              onClick={() => action(r, "approve")}
                            >
                              Одобрить заявку
                            </button>
                            <button
                              className="button"
                              onClick={() => action(r, "reject")}
                            >
                              Отклонить заявку
                            </button>
                          </>
                        )}
                      </div>
                    </article>
                  ))}
                </div>
              )}
              {count > 24 && tab !== "applications" && (
                <nav className="pagination" aria-label="Страницы проверки">
                  <button
                    className="button"
                    disabled={page === 1}
                    onClick={() => setPage(page - 1)}
                  >
                    Назад
                  </button>
                  <span>
                    {page} / {Math.ceil(count / 24)}
                  </span>
                  <button
                    className="button"
                    disabled={page * 24 >= count}
                    onClick={() => setPage(page + 1)}
                  >
                    Далее
                  </button>
                </nav>
              )}
            </>
          )}
        </main>
      </div>
      {dialog && (
        <ActionDialog
          title={actionLabels[dialog.action]}
          action={actionLabels[dialog.action]}
          description={
            dialog.action === "ban"
              ? "Пользователь потеряет доступ к аккаунту. Его публикации и комментарии будут скрыты. Разблокировка не публикует их автоматически."
              : dialog.action === "restore"
                ? "Снимется ограничение модератора. Если материал удалён автором или снят с публикации, он останется недоступен."
                : "Укажите причину решения. Она сохранится в административном журнале."
          }
          close={() => setDialog(null)}
          onConfirm={confirm}
        />
      )}
    </div>
  );
}
