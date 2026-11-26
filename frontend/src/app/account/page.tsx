"use client";
import { useEffect, useState } from "react";
import {
  UserRound,
  KeyRound,
  Mail,
  ShieldCheck,
  Monitor,
  LogOut,
  ArrowUpRight,
} from "lucide-react";
import PublicHeader from "@/components/PublicHeader";
import { api, Row } from "@/lib/api";
export default function Account() {
  const [profile, setProfile] = useState<Row | null>(null),
    [err, setErr] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    api("/api/profile/")
      .then(setProfile)
      .catch((e) => setErr(e.message));
  }, []);
  return (
    <>
      <PublicHeader />
      <main className="account-main" id="main-content">
        <h1>Настройки аккаунта</h1>
        <p className="page-description">
          Ваш профиль и способы защиты аккаунта.
        </p>
        {err && (
          <div className="notice error" role="alert">
            {err}{" "}
            {!profile && (
              <a href="/accounts/login/?next=/account">Войти в аккаунт</a>
            )}
          </div>
        )}
        {notice && (
          <div className="notice success" role="status">
            {notice}
          </div>
        )}
        {!profile && !err && <p role="status">Загрузка настроек…</p>}
        {profile && (
          <div className="settings-grid">
            <section className="surface">
              <div className="surface-heading">
                <UserRound size={22} />
                <h2>Профиль</h2>
              </div>
              <div className="avatar-row">
                {profile.avatar_url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={profile.avatar_url}
                    alt="Ваш аватар"
                    className="avatar avatar-photo avatar-large"
                  />
                ) : (
                  <span className="avatar avatar-large">
                    {(profile.display_name || profile.username)[0]?.toUpperCase()}
                  </span>
                )}
                <div className="avatar-actions">
                  <label className="button small avatar-file-button">
                    {profile.avatar_url ? "Заменить фото" : "Загрузить фото"}
                    <input
                      type="file"
                      accept="image/jpeg,image/png,image/webp"
                      className="sr-only"
                      onChange={async (e) => {
                        const f = e.target.files?.[0];
                        e.target.value = "";
                        if (!f) return;
                        setBusy(true);
                        setErr("");
                        setNotice("");
                        try {
                          const fd = new FormData();
                          fd.append("file", f);
                          await api("/api/profile/avatar/", "POST", fd);
                          setProfile(await api("/api/profile/"));
                          setNotice("Аватар обновлён.");
                        } catch (e: any) {
                          setErr(e.message);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    />
                  </label>
                  {profile.avatar_url && (
                    <button
                      type="button"
                      className="button small"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        setErr("");
                        setNotice("");
                        try {
                          await api("/api/profile/avatar/", "DELETE");
                          setProfile(await api("/api/profile/"));
                          setNotice("Аватар удалён.");
                        } catch (e: any) {
                          setErr(e.message);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      Удалить
                    </button>
                  )}
                  <small className="muted">
                    JPEG, PNG или WebP до 5 МБ. Изображение приводится к квадрату
                    512×512.
                  </small>
                </div>
              </div>
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  setBusy(true);
                  setErr("");
                  setNotice("");
                  try {
                    await api("/api/profile/", "PATCH", {
                      display_name: profile.display_name,
                      bio: profile.bio,
                      website: profile.website,
                    });
                    setNotice("Профиль сохранён.");
                  } catch (e: any) {
                    setErr(e.message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <label className="field" htmlFor="profile-name">
                  Отображаемое имя
                  <input
                    id="profile-name"
                    aria-label="Отображаемое имя"
                    name="name"
                    autoComplete="nickname"
                    maxLength={100}
                    value={profile.display_name}
                    placeholder={profile.username}
                    onChange={(e) =>
                      setProfile({ ...profile, display_name: e.target.value })
                    }
                  />
                </label>
                <label className="field" htmlFor="profile-bio">
                  О себе
                  <textarea
                    id="profile-bio"
                    aria-label="О себе"
                    name="bio"
                    maxLength={1000}
                    rows={4}
                    value={profile.bio}
                    onChange={(e) =>
                      setProfile({ ...profile, bio: e.target.value })
                    }
                  />
                </label>
                <label className="field" htmlFor="profile-website">
                  Сайт
                  <input
                    id="profile-website"
                    aria-label="Сайт"
                    name="url"
                    type="url"
                    autoComplete="url"
                    value={profile.website}
                    placeholder="https://"
                    onChange={(e) =>
                      setProfile({ ...profile, website: e.target.value })
                    }
                  />
                </label>
                <button type="submit" className="button dark" disabled={busy}>
                  {busy ? "Сохраняем…" : "Сохранить профиль"}
                </button>
              </form>
            </section>
            <section className="surface">
              <div className="surface-heading">
                <ShieldCheck size={22} />
                <h2>Безопасность</h2>
              </div>
              <p className="muted">{profile.email}</p>
              <div className="settings-links">
                {[
                  {
                    href: "/accounts/email/",
                    name: "Адрес электронной почты",
                    text: "Подтверждение и смена email",
                    icon: Mail,
                  },
                  {
                    href: "/accounts/password/change/",
                    name: "Пароль",
                    text: "Изменить пароль",
                    icon: KeyRound,
                  },
                  {
                    href: "/accounts/2fa/",
                    name: "Двухфакторная защита",
                    text: "TOTP и резервные коды",
                    icon: ShieldCheck,
                  },
                  {
                    href: "/accounts/sessions/",
                    name: "Активные сеансы",
                    text: "Проверить устройства и завершить сеансы",
                    icon: Monitor,
                  },
                ].map((x) => (
                  <a href={x.href} key={x.href}>
                    <x.icon size={21} />
                    <span>
                      <strong>{x.name}</strong>
                      <small>{x.text}</small>
                    </span>
                    <ArrowUpRight size={18} />
                  </a>
                ))}
              </div>
              <a href="/accounts/logout/" className="button">
                <LogOut size={18} /> Выйти из аккаунта
              </a>
            </section>
          </div>
        )}
      </main>
    </>
  );
}
