// Scroll to the bottom on open, then follow streamed text smoothly as it grows.
// Pause when the user scrolls up. Resume near the bottom and finish following after growth stops.
import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";

const NEAR_BOTTOM_PX = 96;
const SETTLE_MS = 900;

const gapToBottom = (el: HTMLElement) => el.scrollHeight - el.clientHeight - el.scrollTop;
const jumpToBottom = (el: HTMLElement) => { el.scrollTop = el.scrollHeight; };

interface FollowLatestOptions {
  container: RefObject<HTMLElement | null>;
  active: boolean;
  pulse: number;
  enabled?: boolean;
  /** A new viewport or passage starts a fresh reading position. */
  viewKey?: string;
}

export function useFollowLatest({ container, active, pulse, enabled = true, viewKey }: FollowLatestOptions) {
  const following = useRef(true);
  const running = useRef(active);
  const until = useRef(0);
  const frame = useRef(0);
  const lastPulse = useRef<number | null>(null);
  const lastTop = useRef<number | null>(null);
  useLayoutEffect(() => {
    following.current = true;
    lastTop.current = null;
    lastPulse.current = null;

    if (enabled && container.current) jumpToBottom(container.current);
  }, [container, enabled, viewKey]);
  useEffect(() => {
    const el = container.current;

    if (!el || !enabled) return;
    let touchY: number | null = null;
    const stop = () => { following.current = false; };
    const onWheel = (event: WheelEvent) => { if (event.deltaY < 0) stop(); };
    const onKey = (event: KeyboardEvent) => { if (["ArrowUp", "PageUp", "Home"].includes(event.key)) stop(); };
    const onTouchStart = (event: TouchEvent) => { touchY = event.touches.item(0)?.clientY ?? null; };

    const onTouchMove = (event: TouchEvent) => {
      const y = event.touches.item(0)?.clientY;

      if (touchY !== null && y !== undefined && y > touchY + 4) stop();
    };

    let previousTop = el.scrollTop;

    const onScroll = () => {
      const top = el.scrollTop;
      const gap = gapToBottom(el);

      if (gap <= 1 || (top > previousTop && gap <= NEAR_BOTTOM_PX)) following.current = true;
      else if (top < previousTop) following.current = false;
      previousTop = top;
    };

    el.addEventListener("wheel", onWheel, { passive: true });
    el.addEventListener("keydown", onKey);
    el.addEventListener("touchstart", onTouchStart, { passive: true });
    el.addEventListener("touchmove", onTouchMove, { passive: true });
    el.addEventListener("scroll", onScroll, { passive: true });

    return () => {
      el.removeEventListener("wheel", onWheel);
      el.removeEventListener("keydown", onKey);
      el.removeEventListener("touchstart", onTouchStart);
      el.removeEventListener("touchmove", onTouchMove);
      el.removeEventListener("scroll", onScroll);

      if (frame.current) cancelAnimationFrame(frame.current);
      frame.current = 0;
    };
  }, [container, enabled, viewKey]);
  useEffect(() => {
    if (!enabled) return;
    running.current = active;
    const grew = pulse !== lastPulse.current;
    lastPulse.current = pulse;

    if (!active && !grew) return;
    until.current = Math.max(until.current, performance.now() + SETTLE_MS);

    if (frame.current) return;

    const tick = (now: number) => {
      const el = container.current;

      if (!el) {
        frame.current = 0;

        return;
      }

      // An upward movement from the previous automatic position indicates manual scrolling. onScroll resumes following near the bottom.
      if (lastTop.current !== null && el.scrollTop < lastTop.current - 2) following.current = false;
      const gap = gapToBottom(el);

      if (following.current && gap > 0.5) el.scrollTop += Math.max(1, gap * 0.16);
      lastTop.current = following.current ? el.scrollTop : null;
      frame.current = running.current || now < until.current ? requestAnimationFrame(tick) : 0;
    };

    frame.current = requestAnimationFrame(tick);
  }, [container, active, pulse, enabled, viewKey]);
}
