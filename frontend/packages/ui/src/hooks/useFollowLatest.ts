import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { followScrollIntent, type FollowScrollPosition } from "./followScrollState";

const NEAR_BOTTOM_PX = 96;
const SETTLE_MS = 900;

const positionOf = (el: HTMLElement): FollowScrollPosition => ({
  top: el.scrollTop,
  gap: el.scrollHeight - el.clientHeight - el.scrollTop,
  clientHeight: el.clientHeight,
  scrollHeight: el.scrollHeight,
});

const jumpToBottom = (el: HTMLElement) => { el.scrollTop = el.scrollHeight; };

interface FollowLatestOptions {
  container: RefObject<HTMLElement | null>;
  active: boolean;
  pulse: number;
  /** Discrete records used for the unread count, separate from streamed character growth. */
  itemPulse?: number;
  enabled?: boolean;
  /** A new viewport or passage starts a fresh reading position. */
  viewKey?: string;
}

export function useFollowLatest({ container, active, pulse, itemPulse, enabled = true, viewKey }: FollowLatestOptions) {
  const following = useRef(true);
  const running = useRef(active);
  const until = useRef(0);
  const frame = useRef(0);
  const lastPulse = useRef<number | null>(null);
  const lastPosition = useRef<FollowScrollPosition | null>(null);
  const lastItemPulse = useRef(itemPulse);
  const readItemPulse = useRef(itemPulse);
  const latest = useRef({ enabled, viewKey });
  const [awayState, setAwayState] = useState({ enabled, viewKey, value: false });
  const [unreadState, setUnreadState] = useState({ enabled, viewKey, value: 0 });
  const away = awayState.value && awayState.enabled === enabled && awayState.viewKey === viewKey;

  const [jumpToLatest] = useState<() => void>(() => () => {
    following.current = true;
    readItemPulse.current = lastItemPulse.current;
    setAwayState({ ...latest.current, value: false });
    setUnreadState({ ...latest.current, value: 0 });

    if (container.current) jumpToBottom(container.current);
  });

  useLayoutEffect(() => {
    latest.current = { enabled, viewKey };
    following.current = true;
    lastPosition.current = null;
    lastPulse.current = null;
    lastItemPulse.current = itemPulse;
    readItemPulse.current = itemPulse;

    if (enabled && container.current) jumpToBottom(container.current);
  }, [container, enabled, viewKey]); // eslint-disable-line react-hooks/exhaustive-deps -- A view change resets its reading cursor.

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

    if (!el || !enabled) return;

    const update = (next: boolean) => {
      following.current = next;
      setAwayState({ enabled, viewKey, value: !next });
    };

    const stop = () => { update(false); };
    const onWheel = (event: WheelEvent) => { if (event.deltaY < 0) stop(); };
    const onKey = (event: KeyboardEvent) => { if (["ArrowUp", "PageUp", "Home"].includes(event.key)) stop(); };
    let touchY: number | null = null;
    const onTouchStart = (event: TouchEvent) => { touchY = event.touches.item(0)?.clientY ?? null; };

    const onTouchMove = (event: TouchEvent) => {
      const y = event.touches.item(0)?.clientY;

      if (touchY !== null && y !== undefined && y > touchY + 4) stop();
    };

    let previous = positionOf(el);

    const onScroll = () => {
      const current = positionOf(el);
      const intent = followScrollIntent(previous, current, NEAR_BOTTOM_PX);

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

      if (!el) { frame.current = 0;

 return; }

      const current = positionOf(el);

      if (lastPosition.current && followScrollIntent(lastPosition.current, current, NEAR_BOTTOM_PX) === "away") {
        following.current = false;
        setAwayState({ enabled, viewKey, value: true });
      }

      if (following.current && current.gap > 0.5) el.scrollTop += Math.max(1, current.gap * 0.16);
      lastPosition.current = following.current ? positionOf(el) : null;
      frame.current = running.current || now < until.current ? requestAnimationFrame(tick) : 0;
    };

    frame.current = requestAnimationFrame(tick);
  }, [container, active, pulse, enabled, viewKey]);

  const unread = unreadState.enabled === enabled && unreadState.viewKey === viewKey ? unreadState.value : 0;

  return { away, unread, jumpToLatest };
}
