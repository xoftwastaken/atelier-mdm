"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import PublicHeader from "@/components/PublicHeader";
import { api, Row } from "@/lib/api";
export default function Invite() {
  const [session, setSession] = useState<Row | null>(null),
    [token, setToken] = useState(""),
    [message, setMessage] = useState(""),
    [acceptedOrg, setAcceptedOrg] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    setToken(new URLSearchParams(location.search).get("token") || "");
    api("/api/session/")
      .then(setSession)
      .catch((e) => setMessage(e.message));
  }, []);
  return (
    <>
      <PublicHeader />
      <main className="account-main" id="main-content">
        <section className="surface">
          <h1>Приглашение в организацию</h1>
          <p>
            Войдите с адресом электронной почты, на который пришло приглашение.
            Подтвердите этот адрес перед присоединением.
          </p>
          {!session ? (
            <p role="status">Проверяем аккаунт…</p>
          ) : !session.user ? (
            <a
              className="button dark"
              href={
                "/accounts/login/?next=" +
                encodeURIComponent("/invite?token=" + encodeURIComponent(token))
              }
            >
              Войти и продолжить
            </a>
          ) : acceptedOrg ? (
            <Link className="button dark" href={`/workspace?org=${encodeURIComponent(acceptedOrg)}`}>
              Открыть организацию
            </Link>
          ) : (
            <button
              className="button dark"
              disabled={busy || !token}
              onClick={async () => {
                setBusy(true);
                setMessage("");
                try {
                  const result = await api("/api/invitations/accept/", "POST", { token });
                  setAcceptedOrg(result.organization);
                  setMessage("Приглашение принято.");
                } catch (e: any) {
                  setMessage(e.message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? "Присоединяем…" : "Принять приглашение"}
            </button>
          )}
          {message && (
            <p
              className={"notice " + (acceptedOrg ? "success" : "error")}
              role={acceptedOrg ? "status" : "alert"}
            >
              {message}
            </p>
          )}
        </section>
      </main>
    </>
  );
}
