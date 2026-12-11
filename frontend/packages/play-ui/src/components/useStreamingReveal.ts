import { isString } from "@fireside/domain";
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { advanceReveal, DEFAULT_PACE, revealCut, type RevealPace } from "./reveal";

const REDUCED = "(prefers-reduced-motion: reduce)";

const subscribeMotion = (onChange: () => void) => {
  if (typeof window === "undefined" || !("matchMedia" in window)) return () => undefined;
  const query = window.matchMedia(REDUCED);
  query.addEventListener("change", onChange);

  return () => { query.removeEventListener("change", onChange); };
};

const reducedMotion = () => typeof window !== "undefined" && "matchMedia" in window && window.matchMedia(REDUCED).matches;

export function usePrefersReducedMotion(): boolean {
  return useSyncExternalStore(subscribeMotion, reducedMotion, () => false);
}

export interface StreamingRevealOptions {
  /** Resume from an existing reveal position, or start at the beginning by default. */
  from?: number;
  /** Override reveal cadence (defaults to DEFAULT_PACE). */
  pace?: RevealPace;
  /** Immediately snap to the full length (e.g. when the reader fast-forwards the current beat). */
  instant?: boolean;
  /** Report each frame's position for handoff and scroll tracking. */
  onProgress?: (shown: number, total: number) => void;
  /** Invoked once when the reveal catches up to the current target length. */
  onComplete?: () => void;
}

function clampTarget(target: string | number, position: number): number {
  if (isString(target)) return revealCut(target, position);

  return Math.min(Math.max(0, Math.floor(position)), Math.max(0, target));
}

/** Keep the same clock and position across chunks of one message (raw string or visible character count). */
export function useStreamingReveal(
  target: string | number,
  { from = 0, pace = DEFAULT_PACE, instant = false, onProgress, onComplete }: StreamingRevealOptions = {},
) {
  const reduced = usePrefersReducedMotion();
  const total = isString(target) ? target.length : Math.max(0, target);
  const start = clampTarget(target, Math.max(0, from));
  const position = useRef(start);
  const latestTarget = useRef<string | number>(target);
  const latestTotal = useRef(total);
  const latestPace = useRef(pace);
  const progress = useRef(onProgress);
  const complete = useRef(onComplete);
  const completedTotal = useRef<number>(-1);
  const [visible, setVisible] = useState(start);
  const shown = reduced || instant ? total : clampTarget(target, visible);

  if (shown !== visible) setVisible(shown);
  const writing = shown < total;

  useLayoutEffect(() => {
    latestTarget.current = target;
    latestTotal.current = total;
    latestPace.current = pace;
    progress.current = onProgress;
    complete.current = onComplete;
  }, [onComplete, onProgress, pace, target, total]);

  useLayoutEffect(() => {
    if (!writing) {
      position.current = shown;

      if (completedTotal.current !== total) {
        completedTotal.current = total;
        complete.current?.();
      }
    }

    progress.current?.(shown, total);
  }, [shown, total, writing]);

  useEffect(() => {
    if (!writing) return;
    let last = performance.now();

    let frame = requestAnimationFrame(function tick(now) {
      const currentTarget = latestTarget.current;
      const currentTotal = latestTotal.current;
      position.current = advanceReveal(position.current, currentTotal, now - last, latestPace.current);
      setVisible(clampTarget(currentTarget, position.current));
      last = now;
      frame = requestAnimationFrame(tick);
    });

    return () => { cancelAnimationFrame(frame); };
  }, [writing]);

  // The whole visible prefix is settled ink, including for existing fadeFrom consumers.
  return { shown, fadeFrom: shown };
}
