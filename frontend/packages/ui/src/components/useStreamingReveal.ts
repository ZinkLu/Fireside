import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { advanceReveal, revealCut } from "./reveal";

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
  /** Report each frame's position for handoff and scroll tracking. */
  onProgress?: (shown: number, total: number) => void;
}

/** Keep the same clock and position across chunks of one message. */
export function useStreamingReveal(text: string, { from = 0, onProgress }: StreamingRevealOptions = {}) {
  const reduced = usePrefersReducedMotion();
  const start = revealCut(text, Math.max(0, from));
  const position = useRef(start);
  const latest = useRef(text);
  const progress = useRef(onProgress);
  const [visible, setVisible] = useState(start);
  const shown = reduced ? text.length : revealCut(text, visible);

  if (shown !== visible) setVisible(shown);
  const writing = shown < text.length;

  useLayoutEffect(() => {
    latest.current = text;
    progress.current = onProgress;
  }, [text, onProgress]);
  useLayoutEffect(() => {
    if (!writing) position.current = shown;
    progress.current?.(shown, text.length);
  }, [shown, text.length, writing]);

  useEffect(() => {
    if (!writing) return;
    let last = performance.now();

    let frame = requestAnimationFrame(function tick(now) {
      const current = latest.current;
      position.current = advanceReveal(position.current, current.length, now - last);
      setVisible(revealCut(current, position.current));
      last = now;
      frame = requestAnimationFrame(tick);
    });

    return () => { cancelAnimationFrame(frame); };
  }, [writing]);

  // The whole visible prefix is settled ink, including for existing fadeFrom consumers.
  return { shown, fadeFrom: shown };
}
