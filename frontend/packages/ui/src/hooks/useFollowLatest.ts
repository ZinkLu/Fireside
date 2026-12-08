import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { followScrollIntent, smoothScrollDuration, smoothScrollEase, type FollowScrollPosition } from "./followScrollState";

const NEAR_BOTTOM_PX = 96;
const AWAY_GAP_PX = 40;
const SETTLE_MS = 900;

const positionOf = (el: HTMLElement): FollowScrollPosition => ({
  top: el.scrollTop,
  gap: Math.max(0, el.scrollHeight - el.clientHeight - el.scrollTop),
  clientHeight: el.clientHeight,
  scrollHeight: el.scrollHeight,
});

const snapToBottom = (el: HTMLElement) => {
  el.scrollTop = Math.max(0, el.scrollHeight - el.clientHeight);
};

const prefersReducedMotion = (): boolean =>
  typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

interface FollowLatestOptions {
  container: RefObject<HTMLElement | null>;
  active: boolean;
  pulse: number;
  /** Discrete records used for the unread count, separate from streamed character growth. */
  itemPulse?: number;
  enabled?: boolean;
  /** Temporarily lend the scroller to another presentation without resetting its history. */
  suspended?: boolean;
  /** A new viewport or passage starts a fresh reading position. */
  viewKey?: string;
}

export function useFollowLatest({ container, active, pulse, itemPulse, enabled = true, suspended = false, viewKey }: FollowLatestOptions) {
  const following = useRef(true);
  const running = useRef(active);
  const until = useRef(0);
  const frame = useRef(0);
  const jumpFrame = useRef(0);
  const jumpExpectedTop = useRef<number | null>(null);
  const lastPulse = useRef<number | null>(null);
  const lastPosition = useRef<FollowScrollPosition | null>(null);
  const lastItemPulse = useRef(itemPulse);
  const readItemPulse = useRef(itemPulse);
  const snapPending = useRef(false);
  const latest = useRef({ enabled, viewKey });
  const [awayState, setAwayState] = useState({ enabled, viewKey, value: false });
  const [unreadState, setUnreadState] = useState({ enabled, viewKey, value: 0 });
  const away = awayState.value && awayState.enabled === enabled && awayState.viewKey === viewKey;

  const [jumpToLatest] = useState<() => void>(() => () => {
    if (jumpFrame.current) {
      cancelAnimationFrame(jumpFrame.current);
      jumpFrame.current = 0;
    }

    jumpExpectedTop.current = null;
    following.current = true;
    readItemPulse.current = lastItemPulse.current;
    setAwayState({ ...latest.current, value: false });
    setUnreadState({ ...latest.current, value: 0 });

    const el = container.current;

    if (!el) return;

    const startTop = el.scrollTop;
    const targetTop = Math.max(0, el.scrollHeight - el.clientHeight);
    const distance = Math.abs(targetTop - startTop);
    const duration = prefersReducedMotion() ? 0 : smoothScrollDuration(distance);

    if (duration <= 0) {
      snapToBottom(el);

      return;
    }

    const startTime = performance.now();

    const step = (now: number) => {
      const targetEl = container.current;

      if (!targetEl || !following.current) {
        jumpFrame.current = 0;
        jumpExpectedTop.current = null;

        return;
      }

      const liveTarget = Math.max(0, targetEl.scrollHeight - targetEl.clientHeight);
      const progress = Math.min(1, (now - startTime) / duration);
      const eased = smoothScrollEase(progress);
      const nextTop = progress >= 1 ? liveTarget : startTop + (liveTarget - startTop) * eased;
      const landed = progress >= 1 || liveTarget - nextTop <= 0.75;
      const finalTop = landed ? liveTarget : nextTop;

      jumpExpectedTop.current = finalTop;
      targetEl.scrollTop = finalTop;

      if (!landed) {
        jumpFrame.current = requestAnimationFrame(step);
      } else {
        jumpFrame.current = 0;
        jumpExpectedTop.current = null;
        lastPosition.current = positionOf(targetEl);
      }
    };

    jumpFrame.current = requestAnimationFrame(step);
  });

  useLayoutEffect(() => {
    latest.current = { enabled, viewKey };
    following.current = true;

    if (jumpFrame.current) {
      cancelAnimationFrame(jumpFrame.current);
      jumpFrame.current = 0;
    }

    jumpExpectedTop.current = null;

    lastPosition.current = null;
    lastPulse.current = null;
    lastItemPulse.current = itemPulse;
    readItemPulse.current = itemPulse;
    // A presentation holding the scroller keeps its own position; the latest waits until it is handed back.
    snapPending.current = enabled && suspended;

    if (enabled && !suspended && container.current) snapToBottom(container.current);
  }, [container, enabled, viewKey]); // eslint-disable-line react-hooks/exhaustive-deps -- A view change resets its reading cursor.

  const wasSuspended = useRef(suspended);
  useLayoutEffect(() => {
    // The caller has restored its bookmark. New arrivals during suspension may now be below it.
    if (wasSuspended.current && !suspended && container.current) {
      if (snapPending.current) snapToBottom(container.current);
      snapPending.current = false;
      const position = positionOf(container.current);
      following.current = position.gap <= 2;
      lastPosition.current = position;
    }

    wasSuspended.current = suspended;
  }, [container, suspended]);

  useLayoutEffect(() => {
    lastItemPulse.current = itemPulse;
  }, [itemPulse]);

  useEffect(() => {
    const countFrame = requestAnimationFrame(() => {
      if (following.current) readItemPulse.current = itemPulse;
      const value = !following.current && itemPulse !== undefined && readItemPulse.current !== undefined ? Math.max(0, itemPulse - readItemPulse.current) : 0;
      setUnreadState(previous => previous.enabled === enabled && previous.viewKey === viewKey && previous.value === value ? previous : { enabled, viewKey, value });
    });

    return () => { cancelAnimationFrame(countFrame); };
  }, [itemPulse, enabled, viewKey]);

  useEffect(() => {
    const el = container.current;

    if (!el || !enabled || suspended) return;

    const update = (next: boolean) => {
      following.current = next;
      setAwayState((previous) => (
        previous.enabled === enabled && previous.viewKey === viewKey && previous.value === !next
          ? previous
          : { enabled, viewKey, value: !next }
      ));
    };

    if (!following.current) update(false);

    const interruptUpward = () => {
      const current = positionOf(el);

      if (current.scrollHeight - current.clientHeight <= 2) return;

      if (jumpFrame.current) {
        cancelAnimationFrame(jumpFrame.current);
        jumpFrame.current = 0;
        jumpExpectedTop.current = null;
      }

      following.current = false;

      if (current.gap >= AWAY_GAP_PX) {
        setAwayState((previous) => (
          previous.enabled === enabled && previous.viewKey === viewKey && previous.value
            ? previous
            : { enabled, viewKey, value: true }
        ));
      }
    };

    const onWheel = (event: WheelEvent) => { if (event.deltaY < 0) interruptUpward(); };
    const onKey = (event: KeyboardEvent) => { if (["ArrowUp", "PageUp", "Home"].includes(event.key)) interruptUpward(); };
    let touchY: number | null = null;
    const onTouchStart = (event: TouchEvent) => { touchY = event.touches.item(0)?.clientY ?? null; };

    const onTouchMove = (event: TouchEvent) => {
      const y = event.touches.item(0)?.clientY;

      if (touchY !== null && y !== undefined && y > touchY + 4) interruptUpward();
    };

    let previous = positionOf(el);

    const onScroll = () => {
      const current = positionOf(el);

      if (jumpFrame.current) {
        const expected = jumpExpectedTop.current;

        if (expected === null || current.top >= expected - 4) {
          previous = current;

          return;
        }

        cancelAnimationFrame(jumpFrame.current);
        jumpFrame.current = 0;
        jumpExpectedTop.current = null;
      }

      const intent = followScrollIntent(previous, current, NEAR_BOTTOM_PX, AWAY_GAP_PX);

      if (intent === "follow") update(true);
      else if (intent === "away") update(false);
      previous = current;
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

      if (jumpFrame.current) cancelAnimationFrame(jumpFrame.current);
      jumpFrame.current = 0;
      jumpExpectedTop.current = null;
    };
  }, [container, enabled, suspended, viewKey]);

  useEffect(() => {
    if (!enabled || suspended) return;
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

      if (jumpFrame.current) {
        lastPosition.current = positionOf(el);
        frame.current = running.current || now < until.current ? requestAnimationFrame(tick) : 0;

        return;
      }

      const current = positionOf(el);

      if (lastPosition.current && followScrollIntent(lastPosition.current, current, NEAR_BOTTOM_PX, AWAY_GAP_PX) === "away") {
        following.current = false;
        setAwayState({ enabled, viewKey, value: true });
      }

      if (following.current && current.gap > 0.5) el.scrollTop += Math.max(1, current.gap * 0.16);
      lastPosition.current = following.current ? positionOf(el) : null;
      frame.current = running.current || now < until.current ? requestAnimationFrame(tick) : 0;
    };

    frame.current = requestAnimationFrame(tick);
  }, [container, active, pulse, enabled, suspended, viewKey]);

  const unread = unreadState.enabled === enabled && unreadState.viewKey === viewKey ? unreadState.value : 0;

  return { away, unread, jumpToLatest };
}
