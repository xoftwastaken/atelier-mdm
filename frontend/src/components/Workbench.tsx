"use client";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  ClipboardCheck,
  FilePenLine,
  Send,
  Clock3,
} from "lucide-react";
import { api, Row, labels } from "@/lib/api";

const queues = [
  { id: "", label: "Все задачи", icon: ClipboardCheck },
  { id: "prepare", label: "Подготовить", icon: FilePenLine },
  { id: "review", label: "Согласовать", icon: CheckCircle2 },
  { id: "publish", label: "Опубликовать", icon: Send },
  { id: "waiting", label: "Ожидают коллегу", icon: Clock3 },
];
const actions: Record<string, string> = {
  complete: "Заполнить карточку",
  upload: "Добавить фото",
  submit: "Открыть для отправки",
  review: "Проверить изменения",
  publish: "Открыть для публикации",
  waiting: "Посмотреть статус",
};

export default function Workbench({
  org,
  refresh,
  availableQueues,
  canCreateCollection,
  onOpen,
  onNavigate,
}: {
  org: string;
  refresh: number;
  availableQueues: string[];
  canCreateCollection: boolean;
  onOpen: (item: Row) => void;
  onNavigate: (tab: string) => void;
}) {
  const [queue, setQueue] = useState("");
  const [retry, setRetry] = useState(0);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Row | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    setData(null);
    api(`/api/orgs/${org}/workbench/?queue=${queue || "all"}&page=${page}`)
      .then((value) => {
        if (active) setData(value);
      })
      .catch((e) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [org, queue, page, refresh, retry]);
  return (
    <section className="workbench" aria-label="Задачи с мастер-данными">
      <div className="section-heading">
        <div>
          <h2>Следующие действия</h2>
          <p className="muted">
            Задачи учитывают ваши права и доступные коллекции.
          </p>
        </div>
        <button className="button" onClick={() => onNavigate("catalog")}>
          Весь каталог <ArrowRight size={16} />
        </button>
      </div>
      <div className="work-queues" role="group" aria-label="Очереди задач">
        {queues.filter(({ id }) => !id || id === "waiting" || availableQueues.includes(id)).map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            aria-pressed={queue === id}
            className={`work-queue ${queue === id ? "active" : ""}`}
            onClick={() => {
              setQueue(id);
              setPage(1);
            }}
          >
            <Icon size={19} />
            <span>{label}</span>
            {data && (
              <strong>
                {id
                  ? (data.counts?.[id] ?? 0)
                  : ["prepare", "review", "publish"].reduce(
                      (sum, key) => sum + (data.counts?.[key] ?? 0),
                      0,
                    )}
              </strong>
            )}
          </button>
        ))}
      </div>
      {error ? (
        <div className="notice error" role="alert">
          {error}
          <button
            className="button small"
            onClick={() => {
              setPage(1);
              setRetry(value => value + 1);
            }}
          >
            Повторить загрузку
          </button>
        </div>
      ) : loading ? (
        <p className="empty compact" role="status">
          Собираем задачи…
        </p>
      ) : (
        <>
          {!data?.results?.length ? (
            <div className="work-empty">
              <CheckCircle2 size={32} />
              <h3>
                {queue === "waiting"
                  ? "Нет ожидающих записей"
                  : "В этой очереди всё готово"}
              </h3>
              <p>
                {data?.summary?.total === 0 && canCreateCollection
                  ? "Начните с коллекции, затем добавьте первую модель. Физические экземпляры создаются отдельно."
                  : queue === "review" || (!queue && availableQueues.join() === "review")
                    ? "Здесь появятся модели, которые коллеги отправят вам на проверку."
                    : queue === "publish" || (!queue && availableQueues.join() === "publish")
                      ? "Здесь появятся утверждённые модели, готовые к размещению на витрине."
                      : "Здесь появятся записи, для которых у вас есть следующее действие."}
              </p>
              <button
                className="button"
                onClick={() =>
                  onNavigate(
                    data?.summary?.total === 0 && canCreateCollection ? "collections" : "catalog",
                  )
                }
              >
                {data?.summary?.total === 0 && canCreateCollection
                  ? "Открыть коллекции"
                  : "Открыть каталог"}
              </button>
            </div>
          ) : (
            <ul className="work-list">
              {data.results.map((item: Row) => (
                <li key={item.id}>
                  <div>
                    <span className={`badge ${item.state}`}>
                      {labels[item.state] || item.state}
                    </span>
                    <h3>{item.title}</h3>
                    <p>
                      {item.collection_title} · {item.code}
                    </p>
                    <p className="work-reason">{item.reason}</p>
                  </div>
                  <button className="button dark" onClick={() => onOpen(item)}>
                    {actions[item.next_action] || "Открыть карточку"}
                    <ArrowRight size={16} />
                  </button>
                </li>
              ))}
            </ul>
          )}
          {data && data.count > 30 && (
            <nav className="pagination" aria-label="Страницы задач">
              <button
                className="button"
                disabled={page === 1}
                onClick={() => setPage((p) => p - 1)}
              >
                Назад
              </button>
              <span>
                {page} / {Math.ceil(data.count / 30)}
              </span>
              <button
                className="button"
                disabled={page * 30 >= data.count}
                onClick={() => setPage((p) => p + 1)}
              >
                Далее
              </button>
            </nav>
          )}
          {data && (
            <p className="work-summary">
              Всего доступно записей: {data.summary?.total ?? 0} · Черновиков:{" "}
              {data.summary?.draft ?? 0} · На проверке:{" "}
              {data.summary?.review ?? 0} · Утверждено:{" "}
              {data.summary?.approved ?? 0}
            </p>
          )}
        </>
      )}
    </section>
  );
}
