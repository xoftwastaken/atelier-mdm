"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Box,
  Bookmark,
  Compass,
  SearchX,
  ArrowRight,
  Heart,
} from "lucide-react";
import PublicHeader from "@/components/PublicHeader";
import { api, Row } from "@/lib/api";
export default function Home() {
  const [items, setItems] = useState<Row[]>([]),
    [loading, setLoading] = useState(true),
    [err, setErr] = useState(""),
    [page, setPage] = useState(1),
    [count, setCount] = useState(0),
    [params, setParams] = useState<URLSearchParams | null>(null),
    [busy, setBusy] = useState("");
  useEffect(() => setParams(new URLSearchParams(location.search)), []);
  useEffect(() => {
    if (!params) return;
    let dead = false;
    setLoading(true);
    const q = new URLSearchParams(params);
    q.set("page", String(page));
    api("/api/public/catalog/?" + q)
      .then((d) => {
        if (!dead) {
          setItems(d.results);
          setCount(d.count);
          setErr("");
        }
      })
      .catch((e) => !dead && setErr(e.message))
      .finally(() => !dead && setLoading(false));
    return () => {
      dead = true;
    };
  }, [params, page]);
  const favorites = params?.has("favorites"),
    following = params?.has("following");
  function filter(key: string, value: string) {
    const q = new URLSearchParams(params || undefined);
    if (value) q.set(key, value);
    else q.delete(key);
    setPage(1);
    setParams(q);
    history.replaceState(null, "", q.size ? "/?" + q : "/");
  }
  async function save(i: Row) {
    setBusy(i.id);
    try {
      await api(
        `/api/public/catalog/${i.id}/favorite/`,
        i.favorite ? "DELETE" : "PUT",
      );
      setItems((rows) =>
        rows.map((x) => (x.id === i.id ? { ...x, favorite: !x.favorite } : x)),
      );
    } catch (e: any) {
      if (e.status !== 403 && e.status !== 401) {
        setErr(e.message);
        return;
      }
      location.href =
        "/accounts/login/?next=" +
        encodeURIComponent(location.pathname + location.search);
    } finally {
      setBusy("");
    }
  }
  return (
    <>
      <PublicHeader />
      <main className="feed-main" id="main-content">
        <div className="feed-heading">
          <div>
            <h1>
              {favorites
                ? "Сохранённое"
                : following
                  ? "Ваши подписки"
                  : params?.get("q")
                    ? `Поиск: ${params.get("q")}`
                    : "Исследуйте коллекции"}
            </h1>
            <p>
              {favorites
                ? "Предметы, к которым хочется вернуться."
                : following
                  ? "Новые публикации коллекций, за которыми вы следите."
                  : "Находите новые формы, знакомьтесь с авторами и рассматривайте детали."}
            </p>
          </div>
        </div>
        <div className="feed-filters">
          <div className="segmented">
            <button
              aria-pressed={!params?.has("has_3d")}
              className={!params?.has("has_3d") ? "selected" : ""}
              onClick={() => filter("has_3d", "")}
            >
              Все предметы
            </button>
            <button
              aria-pressed={params?.has("has_3d") || false}
              className={params?.has("has_3d") ? "selected" : ""}
              onClick={() => filter("has_3d", "1")}
            >
              <Box size={18} /> С 3D-моделью
            </button>
          </div>
          <label className="feed-sort">
            <span>Сортировка</span>
            <select value={params?.get("sort") || "new"} onChange={(event) =>
              filter("sort", event.target.value === "new" ? "" : event.target.value)}>
              <option value="new">Сначала новые</option>
              <option value="popular">По популярности</option>
              <option value="old">Сначала старые</option>
            </select>
          </label>
        </div>
        {err ? (
          <section className="empty" role="alert">
            <h2>Не удалось загрузить ленту</h2>
            <p>{err}</p>
            <div className="row-actions">
              <button
                className="button"
                onClick={() =>
                  setParams(new URLSearchParams(params || undefined))
                }
              >
                Попробовать снова
              </button>
              <a href="/accounts/login/" className="button dark">
                Войти в аккаунт
              </a>
            </div>
          </section>
        ) : loading ? (
          <div
            className="feed-grid"
            aria-label="Загрузка публикаций"
            aria-busy="true"
          >
            {Array.from({ length: 8 }, (_, n) => (
              <div key={n} className="feed-skeleton">
                <div />
                <span />
                <span />
              </div>
            ))}
          </div>
        ) : !items.length ? (
          <section className="empty feed-empty">
            {params?.get("q") ? (
              <SearchX size={40} />
            ) : favorites ? (
              <Bookmark size={40} />
            ) : (
              <Compass size={40} />
            )}
            <h2>
              {params?.get("q")
                ? "Ничего не найдено"
                : favorites
                  ? "Пока ничего не сохранено"
                  : following
                    ? "В подписках пока тихо"
                    : "Здесь появятся новые коллекции"}
            </h2>
            <p>
              {params?.get("q")
                ? "Попробуйте другое название или уберите фильтры."
                : favorites
                  ? "Сохраняйте понравившиеся предметы с помощью закладки на карточке."
                  : following
                    ? "Откройте понравившийся предмет и подпишитесь на его коллекцию."
                    : "Авторы ещё готовят первые публикации. Загляните немного позже."}
            </p>
            {(favorites || following || params?.toString()) && (
              <a className="button dark" href="/">
                Смотреть все предметы <ArrowRight size={18} />
              </a>
            )}
          </section>
        ) : (
          <div className="feed-grid">
            {items.map((i) => {
              const photo = i.assets.find((a: Row) => a.kind === "photo");
              return (
                <article className="feed-card" key={i.id}>
                  <div className="feed-image">
                    <Link
                      href={`/catalog/${i.id}`}
                      className="feed-image-link"
                      aria-label={`Открыть ${i.title}`}
                    >
                      {photo && (
                        <img src={photo.url} alt={i.title} loading="lazy" />
                      )}
                    </Link>
                    {i.assets.some((a: Row) => a.kind === "glb") && (
                      <span className="media-label">
                        <Box size={16} /> 3D
                      </span>
                    )}
                    <button
                      className={`save-button ${i.favorite ? "saved" : ""}`}
                      aria-label={`${i.favorite ? "Убрать из сохранённого" : "Сохранить"}: ${i.title}`}
                      aria-pressed={i.favorite}
                      disabled={busy === i.id}
                      onClick={() => save(i)}
                    >
                      <Bookmark
                        size={20}
                        fill={i.favorite ? "currentColor" : "none"}
                      />
                    </button>
                  </div>
                  <div className="feed-card-body">
                    <Link href={`/catalog/${i.id}`}>
                      <h2>{i.title}</h2>
                    </Link>
                    <div className="feed-author">
                      <Link href={`/creators/${i.organization_id}`}>
                        <span className="author-dot">
                          {i.organization?.[0]}
                        </span>
                        {i.organization}
                      </Link>
                      <span aria-label={`${i.likes} отметок нравится`}>
                        <Heart size={15} />
                        {i.likes}
                      </span>
                    </div>
                    <p>{i.collection}</p>
                  </div>
                </article>
              );
            })}
          </div>
        )}
        {count > 24 && (
          <nav className="pagination" aria-label="Страницы публикаций">
            <button
              className="button"
              disabled={page === 1}
              onClick={() => {
                setPage(page - 1);
                window.scrollTo(0, 0);
              }}
            >
              Назад
            </button>
            <span>
              Страница {page} из {Math.ceil(count / 24)}
            </span>
            <button
              className="button"
              disabled={page * 24 >= count}
              onClick={() => {
                setPage(page + 1);
                window.scrollTo(0, 0);
              }}
            >
              Далее
            </button>
          </nav>
        )}
      </main>
    </>
  );
}
