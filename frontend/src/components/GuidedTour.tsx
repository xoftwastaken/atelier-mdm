"use client";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { X } from "lucide-react";

export type TourStep = {
  /** CSS-селектор цели; без селектора карточка показывается по центру */
  selector?: string;
  title: string;
  body: string;
};

type Rect = { top: number; left: number; width: number; height: number };

const GAP = 12;
const TOOLTIP_WIDTH = 320;

function readRect(selector?: string): Rect | null {
  if (!selector) return null;
  const el = document.querySelector(selector);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  if (!r.width && !r.height) return null;
  return { top: r.top, left: r.left, width: r.width, height: r.height };
}

/**
 * Интерактивный тур по интерфейсу для новичка. Прогресс хранится в
 * localStorage по ключу storageKey: автозапуск — один раз, повтор —
 * через плавающую кнопку «?».
 */
export default function GuidedTour({
  storageKey,
  steps,
  autoStart = true,
}: {
  storageKey: string;
  steps: TourStep[];
  autoStart?: boolean;
}) {
  const [index, setIndex] = useState<number | null>(null);
  const [rect, setRect] = useState<Rect | null>(null);
  const rafRef = useRef(0);

  const done = useCallback(() => {
    try {
      localStorage.setItem(storageKey, "done");
    } catch {
      /* приватный режим — просто закрываем */
    }
    setIndex(null);
    setRect(null);
  }, [storageKey]);

  const start = useCallback(() => setIndex(0), []);

  useEffect(() => {
    if (!autoStart) return;
    try {
      if (!localStorage.getItem(storageKey)) {
        const t = window.setTimeout(start, 700);
        return () => window.clearTimeout(t);
      }
    } catch {
      /* приватный режим — тур по кнопке */
    }
  }, [storageKey, start, autoStart]);

  const update = useCallback(() => {
    if (index === null || index >= steps.length) return;
    setRect(readRect(steps[index].selector));
  }, [index, steps]);

  // Синхронно после мутации DOM — без лага подсветки.
  useLayoutEffect(() => {
    if (index === null) return;
    update();
  }, [index, update]);

  // Страховка: контент страницы догружается асинхронно (лента, таблицы) —
  // опрашиваем положение цели, пока тур открыт.
  useEffect(() => {
    if (index === null) return;
    const t = window.setInterval(update, 400);
    const onMove = () => {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = requestAnimationFrame(update);
    };
    window.addEventListener("resize", onMove);
    window.addEventListener("scroll", onMove, true);
    return () => {
      window.clearInterval(t);
      window.removeEventListener("resize", onMove);
      window.removeEventListener("scroll", onMove, true);
      cancelAnimationFrame(rafRef.current);
    };
  }, [index, update]);

  useEffect(() => {
    if (index === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") done();
      if (e.key === "ArrowRight") setIndex((i) => (i === null ? i : Math.min(i + 1, steps.length - 1)));
      if (e.key === "ArrowLeft") setIndex((i) => (i === null ? i : Math.max(i - 1, 0)));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [index, done, steps.length]);

  if (index === null) {
    return (
      <button
        type="button"
        className="tour-help"
        aria-label="Обзор интерфейса"
        title="Короткий тур по интерфейсу"
        onClick={start}
      >
        ?
      </button>
    );
  }

  const step = steps[index];
  const target = rect && step.selector ? rect : null;
  const below = target ? target.top + target.height + GAP + 220 < window.innerHeight : true;
  const tooltipStyle: React.CSSProperties = target
    ? {
        left: Math.max(12, Math.min(target.left, window.innerWidth - TOOLTIP_WIDTH - 12)),
        top: below
          ? target.top + target.height + GAP
          : Math.max(12, target.top - GAP - 10),
        transform: below ? undefined : "translateY(-100%)",
        width: Math.min(TOOLTIP_WIDTH, window.innerWidth - 24),
      }
    : {
        left: "50%",
        top: "38%",
        transform: "translate(-50%, -50%)",
        width: Math.min(TOOLTIP_WIDTH, window.innerWidth - 24),
      };

  return (
    <div
      className="tour-overlay"
      role="dialog"
      aria-modal="true"
      aria-label={`Обзор интерфейса: шаг ${index + 1} из ${steps.length}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) done();
      }}
    >
      {target && (
        <div
          className="tour-spotlight"
          style={{
            top: target.top - 6,
            left: target.left - 6,
            width: target.width + 12,
            height: target.height + 12,
          }}
          aria-hidden="true"
        />
      )}
      <section className="tour-card" style={tooltipStyle}>
        <header>
          <span className="tour-counter">
            {index + 1} / {steps.length}
          </span>
          <button
            type="button"
            className="tour-close"
            aria-label="Завершить тур"
            onClick={done}
          >
            <X size={17} />
          </button>
        </header>
        <h2>{step.title}</h2>
        <p>{step.body}</p>
        <div className="tour-dots" aria-hidden="true">
          {steps.map((_, i) => (
            <span key={i} className={i === index ? "active" : ""} />
          ))}
        </div>
        <div className="tour-actions">
          <button type="button" className="button small" onClick={done}>
            Пропустить
          </button>
          <div className="tour-nav">
            {index > 0 && (
              <button
                type="button"
                className="button small"
                onClick={() => setIndex(index - 1)}
              >
                Назад
              </button>
            )}
            <button
              type="button"
              className="button small dark"
              onClick={() =>
                index + 1 >= steps.length ? done() : setIndex(index + 1)
              }
            >
              {index + 1 >= steps.length ? "Готово" : "Далее"}
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
