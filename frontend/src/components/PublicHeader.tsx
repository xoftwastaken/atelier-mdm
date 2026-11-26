"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Compass,
  Bookmark,
  Bell,
  MessageCircle,
  Users,
  Settings2,
  ArrowUpRight,
  Search,
  Grid2X2,
  ShieldCheck,
  LogIn,
  Menu,
  X,
} from "lucide-react";
import { api, Row } from "@/lib/api";
import GuidedTour, { TourStep } from "@/components/GuidedTour";

const VITRINA_STEPS: TourStep[] = [
  {
    title: "Добро пожаловать в ATELIER",
    body: "Это витрина коллекций модного дома: утверждённые предметы с фотографиями и 3D-моделями. Покажем основные действия за минуту.",
  },
  {
    selector: ".global-search",
    title: "Поиск",
    body: "Ищите предметы, коллекции и авторов по названию — например, «пальто» или «бомбер».",
  },
  {
    selector: ".feed-card",
    title: "Карточка предмета",
    body: "Откройте карточку: там фото, интерактивная 3D-модель, описание и обсуждение. Метка «3D» — предмет можно покрутить.",
  },
  {
    selector: ".community-sidebar nav",
    title: "Меню слева",
    body: "«Обзор» — все публикации, «Подписки» — новые предметы коллекций, за которыми вы следите, «Сохранённое» — ваше личное избранное.",
  },
  {
    selector: ".community-sidebar-bottom",
    title: "Аккаунт и авторы",
    body: "Войдите, чтобы сохранять предметы и комментировать. Хотите публиковать свою коллекцию — заявка для авторов и организаций внизу меню.",
  },
  {
    title: "Готово!",
    body: "Тур можно вызвать в любой момент кнопкой «?» в правом нижнем углу. Приятного просмотра.",
  },
];

export function AvatarImage({
  user,
  name,
  className,
}: {
  user?: Row | null;
  name: string;
  className?: string;
}) {
  const url = user?.avatar_url;
  if (url)
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={url}
        alt=""
        className={`avatar avatar-photo ${className || ""}`}
      />
    );
  return (
    <span className={`avatar ${className || ""}`}>
      {name?.[0]?.toUpperCase()}
    </span>
  );
}

export default function PublicHeader() {
  const [session, setSession] = useState<Row | null>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState("");
  const path = usePathname();
  useEffect(() => {
    api("/api/session/")
      .then(setSession)
      .catch(() => {});
    const s = new URLSearchParams(location.search);
    setQuery(s.get("q") || "");
    setMode(
      s.has("favorites")
        ? "favorites"
        : s.has("following")
          ? "following"
          : "explore",
    );
  }, []);
  useEffect(() => {
    if (!open) return;
    const f = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [open]);
  const user = session?.user;
  const organization = session?.organizations?.some(
    (o: Row) =>
      o.owner || o.permissions?.length || o.scoped_permissions?.length,
  );
  const nav = [
    {
      href: "/",
      label: "Обзор",
      icon: Compass,
      active: path === "/" && mode === "explore",
    },
    ...(user
      ? [
          {
            href: "/?following=1",
            label: "Подписки",
            icon: Users,
            active: path === "/" && mode === "following",
          },
          {
            href: "/?favorites=1",
            label: "Сохранённое",
            icon: Bookmark,
            active: path === "/" && mode === "favorites",
          },
          {
            href: "/messages",
            label: "Сообщения",
            icon: MessageCircle,
            active: path === "/messages",
          },
          {
            href: "/notifications",
            label: "Уведомления",
            icon: Bell,
            active: path === "/notifications",
          },
        ]
      : []),
  ];
  return (
    <>
      <GuidedTour storageKey="atelier.tour.vitrina" steps={VITRINA_STEPS} />
      <a href="#main-content" className="skip-link">
        Перейти к содержимому
      </a>
      {open && (
        <button
          className="nav-scrim"
          aria-label="Закрыть навигацию"
          onClick={() => setOpen(false)}
        />
      )}
      <aside
        className={`community-sidebar ${open ? "open" : ""}`}
        aria-label="Главная навигация"
        role={open ? "dialog" : undefined}
        aria-modal={open || undefined}
      >
        {open && (
          <button
            className="menu-close icon-button"
            aria-label="Закрыть меню"
            onClick={() => setOpen(false)}
          >
            <X />
          </button>
        )}
        <Link
          href="/"
          className="community-brand"
          aria-label="Atelier — главная"
        >
          <span className="brand-symbol">a</span>
          <strong>
            atelier<span className="brand-period">.</span>
          </strong>
        </Link>
        <nav>
          {nav.map((n) => (
            <a
              key={n.href}
              href={n.href}
              aria-current={n.active ? "page" : undefined}
              className={n.active ? "active" : ""}
            >
              <n.icon size={22} />
              <span>{n.label}</span>
            </a>
          ))}
        </nav>
        <div className="sidebar-secondary">
          {organization && (
            <Link href="/workspace">
              <Grid2X2 size={21} /> Организация <ArrowUpRight size={16} />
            </Link>
          )}
          {!!user?.platform_permissions?.length && (
            <Link href="/platform">
              <ShieldCheck size={21} /> Управление сайтом
            </Link>
          )}
        </div>
        <div className="community-sidebar-bottom">
          {user ? (
            <>
              <Link
                href="/account"
                className={path === "/account" ? "active" : ""}
              >
                <Settings2 size={21} /> Настройки аккаунта
              </Link>
              <Link href="/account" className="profile-link">
                <AvatarImage user={user} name={user.name} />
                <span>{user.name}</span>
              </Link>
            </>
          ) : (
            <>
              <a href={`/accounts/login/?next=${encodeURIComponent(path)}`} className="button dark">
                <LogIn size={18} aria-hidden="true" /> Войти
              </a>
              <a
                href={`/accounts/signup/?next=${encodeURIComponent(path)}`}
                className="signup-link"
              >
                Создать аккаунт
              </a>
            </>
          )}
          <Link href="/creator" className="creator-link">
            Для авторов и организаций <ArrowUpRight size={15} />
          </Link>
        </div>
      </aside>
      <header className="community-topbar">
        <button
          className="community-menu icon-button"
          aria-label={open ? "Закрыть меню" : "Открыть меню"}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? <X /> : <Menu />}
        </button>
        <form className="global-search" action="/" role="search">
          <Search size={21} />
          <label className="sr-only" htmlFor="global-query">
            Поиск предметов и авторов
          </label>
          <input
            id="global-query"
            name="q"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Поиск предметов, коллекций и авторов"
            autoComplete="off"
          />
          <button type="submit" className="search-submit">
            Найти
          </button>
        </form>
      </header>
    </>
  );
}
