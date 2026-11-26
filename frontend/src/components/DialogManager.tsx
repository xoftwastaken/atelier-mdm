"use client";
import { useEffect } from "react";
/** Keyboard containment and background inertness for the shared legacy/new dialogs. */
export default function DialogManager() {
  useEffect(() => {
    let current: HTMLElement | null = null,
      trigger: HTMLElement | null = null;
    const previous = new Map<HTMLElement, boolean>();
    const restore = () => {
      previous.forEach((v, e) => {
        e.inert = v;
      });
      previous.clear();
    };
    const sync = () => {
      const dialogs = Array.from(
        document.querySelectorAll<HTMLElement>(
          '[role="dialog"][aria-modal="true"]',
        ),
      ).filter((x) => x.getClientRects().length);
      const next = dialogs.at(-1) || null;
      if (next === current) return;
      restore();
      if (!next) {
        current = null;
        trigger?.focus();
        trigger = null;
        return;
      }
      if (!current) trigger = document.activeElement as HTMLElement;
      current = next;
      let child: HTMLElement = next;
      while (child.parentElement && child !== document.body) {
        for (const sibling of Array.from(child.parentElement.children)) {
          if (sibling !== child && sibling instanceof HTMLElement) {
            previous.set(sibling, sibling.inert);
            sibling.inert = true;
          }
        }
        child = child.parentElement;
      }
      requestAnimationFrame(() => {
        if (current === next) {
          const first = next.querySelector<HTMLElement>(
            'input:not([type="hidden"]),select,textarea,button:not([disabled]),a[href]',
          );
          (first || next).focus();
        }
      });
    };
    const key = (e: KeyboardEvent) => {
      if (!current) return;
      if (e.key === "Escape") {
        e.preventDefault();
        current
          .querySelector<HTMLButtonElement>(
            'button[aria-label^="Закрыть"],button[title="Закрыть"]',
          )
          ?.click();
      }
      if (e.key === "Tab") {
        const els = Array.from(
          current.querySelectorAll<HTMLElement>(
            'a[href],button:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),textarea:not([disabled]),[tabindex="0"]',
          ),
        ).filter((x) => x.getClientRects().length);
        const first = els[0],
          last = els.at(-1);
        if (!first) {
          e.preventDefault();
          return;
        }
        if (
          e.shiftKey &&
          (document.activeElement === first ||
            !current.contains(document.activeElement))
        ) {
          e.preventDefault();
          last?.focus();
        } else if (
          !e.shiftKey &&
          (document.activeElement === last ||
            !current.contains(document.activeElement))
        ) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    const obs = new MutationObserver(sync);
    obs.observe(document.body, { childList: true, subtree: true });
    document.addEventListener("keydown", key, true);
    sync();
    return () => {
      restore();
      obs.disconnect();
      document.removeEventListener("keydown", key, true);
    };
  }, []);
  return null;
}
