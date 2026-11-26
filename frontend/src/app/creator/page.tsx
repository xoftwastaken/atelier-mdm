"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { Building2, Check, ArrowRight } from "lucide-react";
import PublicHeader from "@/components/PublicHeader";
import { api, Row } from "@/lib/api";
export default function Creator() {
  const [session, setSession] = useState<Row | null>(null),
    [rows, setRows] = useState<Row[]>([]),
    [name, setName] = useState(""),
    [description, setDescription] = useState(""),
    [err, setErr] = useState(""),
    [another, setAnother] = useState(false),
    [busy, setBusy] = useState(false);
  async function load() {
    const s = await api("/api/session/");
    try {
      setRows(s.user ? await api("/api/applications/?own=1") : []);
    } finally {
      setSession(s);
    }
  }
  useEffect(() => {
    load().catch((e) => setErr(e.message));
  }, []);
  return (
    <>
      <PublicHeader />
      <main className="account-main creator-main" id="main-content">
        <h1>Публикуйте коллекции вместе с командой</h1>
        <p className="page-description">
          Для самостоятельного автора и организации: единый каталог,
          согласование данных и управление доступом. Просматривать и сохранять
          предметы можно без создания организации.
        </p>
        <div className="settings-grid">
          <section className="surface">
            <h2>Как начать</h2>
            <ol className="onboarding-steps">
              <li>
                <span>1</span>
                <div>
                  <h3>Расскажите об организации</h3>
                  <p>Подойдёт и личная студия самостоятельного автора.</p>
                </div>
              </li>
              <li>
                <span>2</span>
                <div>
                  <h3>Дождитесь проверки заявки</h3>
                  <p>
                    Администратор проверит заявку перед открытием публикаций.
                  </p>
                </div>
              </li>
              <li>
                <span>3</span>
                <div>
                  <h3>Подготовьте первую коллекцию</h3>
                  <p>
                    Добавьте модели и фотографии. Если работаете с командой,
                    пригласите участников и назначьте им роли.
                  </p>
                </div>
              </li>
            </ol>
            {session?.organizations?.length > 0 && !rows.some(row => row.organization_id) && (
              <Link className="button dark" href="/workspace">
                Открыть организацию <ArrowRight size={18} />
              </Link>
            )}
          </section>
          <section className="surface">
            <h2>Заявка на организацию</h2>
            {err && (
              <p className="notice error" role="alert">
                {err}
              </p>
            )}
            {!session ? (
              <p>Загрузка…</p>
            ) : !session.user ? (
              <>
                <p>Войдите, чтобы отправить заявку и отслеживать решение.</p>
                <a
                  className="button dark"
                  href="/accounts/login/?next=/creator"
                >
                  Войти
                </a>
              </>
            ) : (
              <>
                {rows.some(row => row.status === "pending") ? (
                  <div className="notice">
                    <p>Заявка отправлена администратору платформы.</p>
                    <button type="button" className="button" disabled={busy} onClick={async () => {
                      setBusy(true);
                      setErr("");
                      try { await load(); }
                      catch (error) { setErr((error as Error).message); }
                      finally { setBusy(false); }
                    }}>Проверить статус заявки</button>
                  </div>
                ) : rows.some(row => row.organization_id) && !another ? (
                  <button type="button" className="button" onClick={() => setAnother(true)}>
                    Подать ещё одну заявку
                  </button>
                ) : <form
                  onSubmit={async (e) => {
                    e.preventDefault();
                    setBusy(true);
                    setErr("");
                    try {
                      await api("/api/applications/", "POST", {
                        name,
                        description,
                      });
                      setName("");
                      setDescription("");
                      setAnother(false);
                      await load();
                    } catch (e: any) {
                      setErr(e.message);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  <label className="field" htmlFor="org-name">
                    Название организации
                    <input
                      id="org-name"
                      required
                      maxLength={140}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </label>
                  <label className="field" htmlFor="org-description">
                    О чём ваши коллекции
                    <textarea
                      id="org-description"
                      required
                      maxLength={4000}
                      rows={4}
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                    />
                  </label>
                  <button
                    className="button dark"
                    disabled={busy}
                  >
                    {busy ? "Отправляем…" : "Отправить заявку"}
                  </button>
                </form>}
                {rows.map((r) => (
                  <article className="application-status" key={r.id}>
                    <Building2 size={20} />
                    <div>
                      <strong>{r.name}</strong>
                      <p>{{
                        approved: "Организация открыта",
                        pending: "На рассмотрении",
                        rejected: "Заявка отклонена",
                      }[r.status as "approved" | "pending" | "rejected"]}</p>
                      {r.decision_note && <p>{r.decision_note}</p>}
                      {r.status === "approved" && r.organization_id && (
                        <Link className="button dark"
                          href={`/workspace?org=${r.organization_id}&tab=collections`}>
                          Открыть коллекции организации <ArrowRight size={16} />
                        </Link>
                      )}
                    </div>
                  </article>
                ))}
              </>
            )}
          </section>
        </div>
      </main>
    </>
  );
}
