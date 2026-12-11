import { useReducedMotion } from "@fireside/ui";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

type StoryView = "stream" | "immersive";

const atEnd = (el: HTMLElement) => el.scrollHeight - el.clientHeight - el.scrollTop <= 2;

/** The event at the reading line, including a continuation beat without its own jump ID. */
function readingAnchor(el: HTMLElement) {
  const top = el.getBoundingClientRect().top;
  const line = top + el.clientHeight * 0.45;
  const rows = el.querySelectorAll<HTMLElement>("[data-story-seq]");

  let lo = 0;
  let hi = rows.length;

  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);

    if (rows[mid].getBoundingClientRect().bottom < line) lo = mid + 1;
    else hi = mid;
  }

  if (lo === rows.length) return null;
  const row = rows[lo];

  return { row, offset: row.getBoundingClientRect().top - top };
}

export function useStoryPresentation(
  view: StoryView, onChange: (view: StoryView) => void, readingKey: string, beat: string | undefined,
) {
  const reducedMotion = useReducedMotion();
  const host = useRef<HTMLElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const [history, setHistory] = useState<{ key: string; seq?: number }>();
  const bookmark = useRef<{ top: number; anchor: ReturnType<typeof readingAnchor> } | null>(null);
  const wheel = useRef({ last: -Infinity, distance: 0, eligible: false });
  const transitioning = useRef(false);

  useLayoutEffect(() => {
    bookmark.current = null;
    wheel.current.eligible = false;
  }, [readingKey]);

  // Restore the same line even if more events arrived or a draft grew while the reader was on stage.
  useLayoutEffect(() => {
    const el = scroller.current;

    if (!el) return;

    if (view === "immersive") el.scrollTo({ top: 0, behavior: "instant" });
    else if (bookmark.current) {
      const { top, anchor } = bookmark.current;
      el.scrollTo({ top, behavior: "instant" });

      if (anchor?.row.isConnected) el.scrollBy({ top: anchor.row.getBoundingClientRect().top - el.getBoundingClientRect().top - anchor.offset, behavior: "instant" });
      bookmark.current = null;
    }
  }, [scroller, view, beat]);

  const switchView = useCallback(() => {
    const el = scroller.current;

    if (!el || transitioning.current) return;
    const next = view === "stream" ? "immersive" : "stream";

    if (view === "stream") bookmark.current = { top: el.scrollTop, anchor: readingAnchor(el) };
    const focusRegion = document.activeElement?.matches(".fs-story-enter, .fs-story-back");

    const update = () => {
      flushSync(() => { onChange(next); });

      if (focusRegion) el.focus({ preventScroll: true });
    };

    if (!("startViewTransition" in document) || reducedMotion) {
      update();

      return;
    }

    transitioning.current = true;
    document.documentElement.dataset.storyTransition = next;
    const transition = document.startViewTransition(update);
    void transition.finished.finally(() => {
      transitioning.current = false;
      delete document.documentElement.dataset.storyTransition;
    });
  }, [onChange, reducedMotion, scroller, view]);

  useEffect(() => {
    const area = host.current;
    const el = scroller.current;

    if (!area || !el) return;
    let raf = 0;

    const readPosition = () => {
      raf = 0;
      const row = atEnd(el) ? undefined : readingAnchor(el)?.row;
      const seq = row ? Number(row.dataset.storySeq) : undefined;
      setHistory((prev) => prev?.key === readingKey && prev.seq === seq ? prev : { key: readingKey, seq });
    };

    const scroll = () => {
      if (!raf && view === "stream") raf = requestAnimationFrame(readPosition);
    };

    scroll();
    el.addEventListener("scroll", scroll, { passive: true });

    // A gesture qualifies only if it STARTS at the edge. Native scrolling, including its
    // momentum and programmatic anchoring, never calls switchView.
    const available = (target: EventTarget | null) => {
      if (!(target instanceof Element) || target.closest("input,textarea,select,[contenteditable=true],.fs-wing-handle")) return false;

      if (view === "stream") return el.contains(target) && atEnd(el);

      for (let node: Element | null = target; node && node !== area; node = node.parentElement) {
        if (node.scrollTop > 2 && /(auto|scroll)/.test(getComputedStyle(node).overflowY)) return false;
      }

      return true;
    };

    const direction = view === "stream" ? 1 : -1;

    const onWheel = (event: WheelEvent) => {
      if (event.ctrlKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return;
      const gesture = wheel.current;
      const now = performance.now();

      if (now - gesture.last > 200) {
        gesture.eligible = available(event.target) && event.deltaY * direction > 0;
        gesture.distance = 0;
      }

      gesture.last = now;

      if (!gesture.eligible || event.deltaY * direction <= 0 || !available(event.target)) return;
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? el.clientHeight : 1;
      gesture.distance += Math.abs(event.deltaY) * unit;

      if (gesture.distance >= 44) {
        event.preventDefault();
        gesture.eligible = false;
        switchView();
      }
    };

    let touch: { x: number; y: number; crossed: boolean } | null = null;

    const onStart = (event: TouchEvent) => {
      const finger = event.touches[0];
      touch = event.touches.length === 1 && available(event.target) ? { x: finger.clientX, y: finger.clientY, crossed: false } : null;
    };

    const onMove = (event: TouchEvent) => {
      if (!touch) return;
      const finger = event.touches[0];
      const dy = touch.y - finger.clientY;

      if (event.touches.length !== 1 || dy * direction < -5 || Math.abs(finger.clientX - touch.x) > Math.abs(dy) + 8) touch = null;
      else if (dy * direction > 0 && available(event.target)) {
        // Claim the edge swipe on its first move, before the browser can start a native fling
        // that would keep moving the restored timeline after the presentation changes.
        event.preventDefault();

        touch.crossed = dy * direction >= 44;
      }
    };

    const endTouch = () => {
      // Release the contact before changing the scroll surface. Its last move and
      // kinetic tail would otherwise keep scrolling the newly restored transcript.
      if (touch?.crossed) switchView();
      touch = null;
    };

    const cancelTouch = () => { touch = null; };

    const onKey = (event: KeyboardEvent) => {
      const keys = view === "stream" ? ["ArrowDown", "PageDown"] : ["ArrowUp", "PageUp"];

      if (event.repeat || event.altKey || event.ctrlKey || event.metaKey || !keys.includes(event.key) || !available(event.target)) return;
      event.preventDefault();
      switchView();
    };

    area.addEventListener("wheel", onWheel, { passive: false });
    area.addEventListener("touchstart", onStart, { passive: true });
    area.addEventListener("touchmove", onMove, { passive: false });
    area.addEventListener("touchend", endTouch);
    area.addEventListener("touchcancel", cancelTouch);
    area.addEventListener("keydown", onKey);

    return () => {
      cancelAnimationFrame(raf);
      el.removeEventListener("scroll", scroll);
      area.removeEventListener("wheel", onWheel);
      area.removeEventListener("touchstart", onStart);
      area.removeEventListener("touchmove", onMove);
      area.removeEventListener("touchend", endTouch);
      area.removeEventListener("touchcancel", cancelTouch);
      area.removeEventListener("keydown", onKey);
    };
  }, [host, scroller, view, switchView, readingKey]);

  return { host, scroller, historySeq: view === "stream" && history?.key === readingKey ? history.seq : undefined, switchView };
}
