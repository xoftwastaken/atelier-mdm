"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, Box, Globe } from "lucide-react";
import PublicHeader, { AvatarImage } from "@/components/PublicHeader";
import { api, Row } from "@/lib/api";

export default function AuthorPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const [id, setId] = useState<string | null>(null);
  const [author, setAuthor] = useState<Row | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    params.then((p) => setId(p.id));
  }, [params]);
  useEffect(() => {
    if (!id) return;
    api(`/api/public/authors/${id}/`)
      .then(setAuthor)
      .catch((e) => setErr(e.message));
  }, [id]);
  return (
    <>
      <PublicHeader />
      <main className="feed-main" id="main-content">
        {err && (
          <div className="notice error" role="alert">
            {err}
          </div>
        )}
        {!author && !err ? (
          <p role="status">Загружаем профиль…</p>
        ) : author ? (
          <>
            <div className="creator-head">
              <AvatarImage
                user={author}
                name={author.name}
                className="avatar-large"
              />
              <div>
                <h1>{author.name}</h1>
                {author.bio && <p>{author.bio}</p>}
                <p className="muted">
                  {author.publications.length}{" "}
                  {plural(author.publications.length, [
                    "публикация",
                    "публикации",
                    "публикаций",
                  ])}
                  {author.website && (
                    <>
                      {" · "}
                      <a
                        href={author.website}
                        target="_blank"
                        rel="noreferrer"
                        className="text-link"
                      >
                        <Globe size={15} /> сайт автора
                      </a>
                    </>
                  )}
                </p>
              </div>
            </div>
            {author.publications.length ? (
              <div className="feed-grid">
                {author.publications.map((i: Row) => {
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
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <section className="empty feed-empty">
                <h2>Публикаций пока нет</h2>
                <p>Этот автор ещё не публиковал предметы в общей витрине.</p>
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
