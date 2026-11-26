"use client";
import { CheckCircle2, Circle, ArrowRight, RefreshCw } from "lucide-react";
import { Row } from "@/lib/api";

export default function RecordReadiness({
  data,
  loading,
  error,
  editable,
  uploadable,
  onRetry,
  onEdit,
  onUpload,
  onSubmit,
  onCompare,
  onApprove,
  onReject,
  onPublish,
}: {
  data: Row | null;
  loading: boolean;
  error: string;
  editable: boolean;
  uploadable: boolean;
  onRetry: () => void;
  onEdit: () => void;
  onUpload: () => void;
  onSubmit: () => void;
  onCompare: () => void;
  onApprove: () => void;
  onReject: () => void;
  onPublish: () => void;
}) {
  if (loading)
    return (
      <p className="record-readiness" role="status">
        Проверяем готовность и следующий шаг…
      </p>
    );
  if (error || !data)
    return (
      <div className="notice error" role="alert">
        Не удалось проверить готовность. {error}
        <button className="button small" onClick={onRetry}>
          <RefreshCw size={15} />
          Повторить проверку
        </button>
      </div>
    );
  const status: Record<string, string> = {
    none: "Ещё не опубликовано",
    live: "Опубликовано в витрине",
    scheduled: "Публикация запланирована",
    withdrawn: "Публикация снята",
    hidden: "Скрыто модератором",
    unavailable: "Публикация недоступна: прежний публикатор отключён",
    embargoed: "Публикация под эмбарго",
  };
  return (
    <section className="record-readiness" aria-label="Готовность мастер-записи">
      <h3>Следующий шаг</h3>
      {data.last_rejection && (
        <p className="review-feedback">
          <strong>Вернули на доработку:</strong>{" "}
          {typeof data.last_rejection === "string"
            ? data.last_rejection
            : data.last_rejection.note}
        </p>
      )}
      <ul className="readiness-checks">
        {(data.checks || []).map((check: Row) => (
          <li key={check.key} className={check.complete ? "complete" : ""}>
            {check.complete ? <CheckCircle2 size={18} /> : <Circle size={18} />}
            <span>{check.label}</span>
            <span className="sr-only">{check.complete === null ? "Проверка ограничена правами доступа" : check.complete ? "Готово" : "Нужно заполнить"}</span>
            {check.message && <small>{check.message}</small>}
            {!check.complete &&
              ((check.action === "edit" && editable && data.next_action !== "complete") ||
                (check.action === "upload" && uploadable && data.next_action !== "upload")) && (
                <button
                  className="text-link"
                  onClick={check.action === "upload" ? onUpload : onEdit}
                >
                  {check.action === "upload" ? "Добавить фото" : "Заполнить"}
                </button>
              )}
          </li>
        ))}
      </ul>
      {data.issues?.length > 0 && (
        <ul className="quality-issues">
          {data.issues.map((issue: Row, index: number) => (
            <li key={`${issue.code}-${index}`}>{issue.message}</li>
          ))}
        </ul>
      )}
      {data.waiting_reason && (
        <p className="handoff-note">{data.waiting_reason}</p>
      )}
      <div className="readiness-actions">
        {editable && data.next_action !== "complete" && <button className="button" onClick={onEdit}>Изменить данные</button>}
        {data.next_action === "complete" && editable && (
          <button className="button dark" onClick={onEdit}>
            Заполнить данные <ArrowRight size={16} />
          </button>
        )}
        {data.next_action === "upload" && uploadable && (
          <button className="button dark" onClick={onUpload}>
            Добавить фотографию <ArrowRight size={16} />
          </button>
        )}
        {data.can_submit && (
          <button className="button dark" onClick={onSubmit}>
            Отправить на проверку <ArrowRight size={16} />
          </button>
        )}
        {data.can_review && (
          <>
            <button className="button" onClick={onCompare}>
              Что изменилось
            </button>
            <button
              className="button dark"
              disabled={!data.can_approve}
              onClick={onApprove}
            >
              Утвердить данные
            </button>
            <button className="button" onClick={onReject}>
              Вернуть на доработку
            </button>
          </>
        )}
        {data.can_publish && data.next_action === "publish" && (
          <button className="button dark" onClick={onPublish}>
            Подготовить публикацию <ArrowRight size={16} />
          </button>
        )}
      </div>
      <div className="publication-state">
        <strong>
          {status[data.publication?.status] || "Статус публикации неизвестен"}
        </strong>
        {data.publication?.has_current_draft && (
          <p>
            В витрине сохранена ранее опубликованная копия. Текущие правки её не
            заменяют.
          </p>
        )}
        {data.publication?.status === "scheduled" &&
          data.publication?.scheduled_at && (
            <p>
              {new Date(data.publication.scheduled_at).toLocaleString("ru-RU")}
            </p>
          )}
        {data.publication?.url && data.publication?.status === "live" && (
          <a href={data.publication.url} target="_blank" rel="noreferrer">
            Посмотреть в витрине ↗
          </a>
        )}
      </div>
    </section>
  );
}
