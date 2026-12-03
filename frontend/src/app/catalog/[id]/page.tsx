"use client";
import { use, useEffect, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import {
  Heart,
  Bookmark,
  Box,
  ImageIcon,
  ArrowLeft,
  Download,
  Bell,
  Flag,
  Trash2,
  Send,
} from "lucide-react";
import PublicHeader from "@/components/PublicHeader";
import ActionDialog from "@/components/ActionDialog";
import { api, Row, date } from "@/lib/api";
const Viewer = dynamic(() => import("@/components/Viewer"), {
  ssr: false,
  loading: () => (
    <div className="viewer">
      <div className="viewer-status">Подготовка 3D-просмотра…</div>
    </div>
  ),
});
export default function Detail({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [item, setItem] = useState<Row | null>(null),
    [comments, setComments] = useState<Row[]>([]),
    [err, setErr] = useState(""),
    [selected, setSelected] = useState<Row | null>(null),
    [message, setMessage] = useState(""),
    [note, setNote] = useState(""),
    [user, setUser] = useState<Row | null>(null);
  const [report, setReport] = useState<{ path: string; kind: "publication" | "comment" } | null>(null);
  async function load() {
    try {
      const [i, c, s] = await Promise.all([
        api(`/api/public/catalog/${id}/`),
        api(`/api/public/comments/${id}/`),
        api("/api/session/"),
      ]);
      setItem(i);
      setComments(c);
      setUser(s.user);
      setSelected((p) => p || i.assets[0]);
    } catch (e: any) {
      setErr(e.message);
    }
  }
  useEffect(() => {
    load();
  }, [id]);
  async function run(fn: () => Promise<any>, msg = "") {
    if (!user) {
      location.href =
        "/accounts/login/?next=" + encodeURIComponent(location.pathname);
      return;
    }
    setErr("");
    try {
      await fn();
      setNote(msg);
      await load();
    } catch (e: any) {
      setErr(e.message);
    }
  }
  return (
    <>
      <PublicHeader />
      <main className="detail-main" id="main-content">
        <Link href="/" className="back">
          <ArrowLeft size={16} /> Все предметы
        </Link>
        {err && (
          <div className="notice error" role="alert">
            {err}
          </div>
        )}
        {!item ? (
          <div className="empty">
            {err ? "Предмет недоступен." : "Загружаем предмет…"}
          </div>
        ) : (
          <>
            <div className="detail-grid">
              <div>
                <div className="detail-media">
                  {selected?.kind === "glb" ? (
                    <Viewer url={selected.url} />
                  ) : selected?.kind === "photo" ? (
                    <img src={selected.url} alt={item.title} />
                  ) : (
                    <div className="empty">Выберите фото или 3D</div>
                  )}
                </div>
                <div className="media-tabs">
                  {item.assets
                    .filter((a: Row) => a.kind !== "document")
                    .map((a: Row, n: number) => (
                      <button
                        key={a.id}
                        className={selected?.id === a.id ? "selected" : ""}
                        onClick={() => setSelected(a)}
                      >
                        {a.kind === "glb" ? (
                          <Box size={17} />
                        ) : (
                          <ImageIcon size={17} />
                        )}{" "}
                        {a.kind === "glb" ? "Модель 3D" : `Фото ${n + 1}`}
                      </button>
                    ))}
                </div>
              </div>
              <section className="detail-info">
                <Link
                  className="detail-author"
                  href={`/creators/${item.organization_id}`}
                >
                  <span>{item.organization[0]}</span>
                  {item.organization}
                </Link>
                <h1>{item.title}</h1>
                <p className="muted">{item.collection}</p>
                <div className="detail-description">
                  {item.description ||
                    "Автор пока не добавил описание предмета."}
                </div>
                <dl>
                  <div>
                    <dt>Цвет</dt>
                    <dd>{item.color || "Не указан"}</dd>
                  </div>
                  <div>
                    <dt>Год</dt>
                    <dd>{item.year || "Не указан"}</dd>
                  </div>
                  <div>
                    <dt>Формат</dt>
                    <dd>
                      {item.assets.some((a: Row) => a.kind === "glb")
                        ? "Фото + интерактивная 3D-модель"
                        : "Фотографии"}
                    </dd>
                  </div>
                </dl>
                <div className="detail-actions">
                  <button
                    className={item.liked ? "button dark" : "button"}
                    onClick={() =>
                      run(() =>
                        api(
                          `/api/public/catalog/${id}/like/`,
                          item.liked ? "DELETE" : "PUT",
                        ),
                      )
                    }
                  >
                    <Heart
                      size={18}
                      fill={item.liked ? "currentColor" : "none"}
                    />{" "}
                    {item.likes}
                  </button>
                  <button
                    className={item.favorite ? "button dark" : "button"}
                    onClick={() =>
                      run(() =>
                        api(
                          `/api/public/catalog/${id}/favorite/`,
                          item.favorite ? "DELETE" : "PUT",
                        ),
                      )
                    }
                  >
                    <Bookmark size={18} />
                    {item.favorite ? "Сохранено" : "В избранное"}
                  </button>
                </div>
                <button
                  className="button full"
                  onClick={() =>
                    run(
                      () =>
                        api(
                          `/api/public/follow/${item.collection_id}/`,
                          item.following ? "DELETE" : "PUT",
                        ),
                      item.following
                        ? "Подписка отменена."
                        : "Вы подписались на новые публикации коллекции.",
                    )
                  }
                >
                  <Bell size={16} />
                  {item.following
                    ? "Отписаться от коллекции"
                    : "Следить за коллекцией"}
                </button>
                {item.allow_download && selected && (
                  <a
                    className="button full"
                    href={`${selected.url}?download=1`}
                  >
                    <Download size={16} />
                    Скачать выбранный материал
                  </a>
                )}
                <p className="fine">
                  {item.allow_download
                    ? "Автор разрешил скачивание. Права на использование материалов сохраняются за правообладателем."
                    : "Скачивание исходных материалов отключено автором."}
                </p>
                <button
                  className="button full"
                  onClick={() => setReport({ path: `/api/public/catalog/${id}/report/`, kind: "publication" })}
                >
                  <Flag size={17} /> Пожаловаться на публикацию
                </button>
                {note && (
                  <div className="notice success" role="status">
                    {note}
                  </div>
                )}
              </section>
            </div>
            <section className="comments">
              <div className="section-heading">
                <h2>
                  Обсуждение <span className="count">{comments.length}</span>
                </h2>
                <span className="muted">Уважайте авторов и друг друга</span>
              </div>
              {user ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    run(async () => {
                      await api(`/api/public/comments/${id}/`, "POST", {
                        text: message,
                      });
                      setMessage("");
                    });
                  }}
                >
                  <label className="sr-only" htmlFor="comment-message">
                    Ваш комментарий
                  </label>
                  <textarea
                    id="comment-message"
                    required
                    maxLength={3000}
                    value={message}
                    onChange={(e) => setMessage(e.target.value)}
                    placeholder="Что вам особенно понравилось?"
                  />
                  <button className="button dark">
                    <Send size={16} />
                    Опубликовать
                  </button>
                </form>
              ) : (
                <div className="notice">
                  <a href={`/accounts/login/?next=${encodeURIComponent("/catalog/" + id)}`}>
                    Войдите
                  </a>
                  , чтобы оценивать предметы и участвовать в обсуждении.
                </div>
              )}
              {comments.map((c) => (
                <article className="comment" key={c.id}>
                  {c.user__avatar ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={`/api/avatars/${c.user_id}/`}
                      alt=""
                      className="avatar avatar-photo"
                    />
                  ) : (
                    <div className="avatar">
                      {c.user__username[0].toUpperCase()}
                    </div>
                  )}
                  <div>
                    <Link href={`/authors/${c.user_id}`}>
                      {c.user__display_name || c.user__username}
                    </Link>
                    <time>{date(c.created_at)}</time>
                    <p>{c.text}</p>
                    {c.parent && (
                      <small className="muted">Ответ на комментарий</small>
                    )}
                  </div>
                  <div className="comment-tools">
                    <button
                      title="Пожаловаться"
                      aria-label="Пожаловаться на комментарий"
                      onClick={() => setReport({ path: `/api/comments/${c.id}/`, kind: "comment" })}
                    >
                      <Flag size={15} />
                    </button>
                    {user?.id === c.user_id && (
                      <button
                        title="Удалить свой комментарий"
                        aria-label="Удалить свой комментарий"
                        onClick={() =>
                          run(() => api(`/api/comments/${c.id}/`, "DELETE"))
                        }
                      >
                        <Trash2 size={15} />
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </section>
          </>
        )}
      </main>
      {report && (
        <ActionDialog
          title="Пожаловаться"
          action="Отправить жалобу"
          description={report.kind === "comment"
            ? "Расскажите, какое правило нарушено. Жалобу рассмотрит модератор модного дома."
            : "Расскажите, какое правило нарушено. Жалобу рассмотрит модератор платформы."}
          close={() => setReport(null)}
          onConfirm={async (reason) => {
            if (!user) {
              location.href =
                "/accounts/login/?next=" +
                encodeURIComponent(location.pathname);
              return;
            }
            await api(report.path, "POST", { reason });
            setNote("Жалоба отправлена модераторам.");
          }}
        />
      )}
    </>
  );
}
