"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, Box, Bookmark, MessageCircle, Users } from "lucide-react";
import PublicHeader from "@/components/PublicHeader";
import { api, list, Row } from "@/lib/api";

export default function CreatorPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const [id, setId] = useState<string | null>(null);
  const [org, setOrg] = useState<Row | null>(null);
  const [items, setItems] = useState<Row[]>([]);
  const [collectionFilter, setCollectionFilter] = useState<string>("");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    params.then((p) => setId(p.id));
  }, [params]);
  useEffect(() => {
    if (!id) return;
    setLoading(true);
    api(`/api/public/organizations/${id}/`)
      .then(setOrg)
      .catch((e) => setErr(e.message))
      .finally(() => setLoading(false));
    api(`/api/public/catalog/?organization=${id}`)
      .then((d) => setItems(list(d)))
      .catch(() => {});
  }, [id]);
  const shown = collectionFilter
    ? items.filter((i: Row) => i.collection_id === collectionFilter)
    : items;
  const orgName = org?.name || "Организация";
  return (
    <>
      <PublicHeader />
      <main className="feed-main" id="main-content">
        {err && (
          <div className="notice error" role="alert">
            {err}
          </div>
        )}
        {loading ? (
          <p role="status">Загружаем профиль…</p>
        ) : org ? (
          <>
            <div className="creator-head">
              <span className="creator-logo" aria-hidden="true">
                {orgName[0]?.toUpperCase()}
              </span>
              <div>
                <h1>{orgName}</h1>
                <p className="muted">
                  <span aria-label="Публикаций">
                    {org.publications_count}{" "}
                    {plural(org.publications_count, [
                      "публикация",
                      "публикации",
                      "публикаций",
                    ])}
                  </span>
                  {" · "}
                  <span aria-label="Участников">
                    {org.members_count}{" "}
                    {plural(org.members_count, [
                      "участник",
                      "участника",
                      "участников",
                    ])}
                  </span>
                </p>
              </div>
              {org.publications_count > 0 && <Link className="button dark" href={`/messages?to=${org.id}`}>
                <MessageCircle size={17} aria-hidden="true" /> Написать
              </Link>}
            </div>
            {org.collections?.length > 0 && (
              <div className="filter-bar">
                <button
                  className={`filter-chip ${!collectionFilter ? "active" : ""}`}
                  aria-pressed={!collectionFilter}
                  onClick={() => setCollectionFilter("")}
                >
                  Все публикации
                </button>
                {org.collections.map((c: Row) => (
                  <button
                    key={c.id}
                    className={`filter-chip ${
                      collectionFilter === c.id ? "active" : ""
                    }`}
                    aria-pressed={collectionFilter === c.id}
                    onClick={() => setCollectionFilter(c.id)}
                  >
                    {c.title}
                    {c.season ? ` · ${c.season}` : ""}
                  </button>
                ))}
              </div>
            )}
            {shown.length ? (
              <div className="feed-grid">
                {shown.map((i: Row) => {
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
                      </div>
                      <div className="feed-card-body">
                        <Link href={`/catalog/${i.id}`}>
                          <h2>{i.title}</h2>
                        </Link>
                        <div className="feed-author">
                          <span>{i.collection}</span>
                          <span aria-label={`${i.likes} отметок нравится`}>
                            <Bookmark size={15} className="sr-only" />
                            {i.likes}
                          </span>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <section className="empty feed-empty">
                <Users size={40} />
                <h2>Опубликованных предметов пока нет</h2>
                <p>
                  {collectionFilter
                    ? "В этой коллекции ещё нет публичных публикаций."
                    : "Эта организация ещё не публиковала предметы в общей витрине."}
                </p>
                <Link className="button dark" href="/">
                  Смотреть все предметы <ArrowRight size={18} />
                </Link>
              </section>
            )}
          </>
        ) : null}
      </main>
    </>
  );
}

function plural(n: number, forms: [string, string, string]): string {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return forms[0];
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return forms[1];
  return forms[2];
}
