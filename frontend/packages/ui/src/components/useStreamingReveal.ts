// 流式文字的逐字铺开（StreamingText 与创作助手的回复共用）：显示位置追着已到达的全文走（reveal.ts），
// 并记下哪些字刚出现、还在淡入。动作减弱（prefers-reduced-motion）时不铺开，文字到了就显示。
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { advanceReveal, revealCut } from "./reveal";

/** 新出现的字淡入多久（与 streaming-text.css 的动画时长一致）。 */
const FADE_MS = 560;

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
  /** 从第几个字接着显示（接上另一处已经显示到的位置）；缺省从头。 */
  from?: number;
  /** 每一帧显示到的位置：供接力与跟随滚动。 */
  onProgress?: (shown: number, total: number) => void;
}

/** 逐字铺开的位置：``shown`` 是显示到第几个字，``fadeFrom`` 之后的字刚出现、还在淡入。 */
export function useStreamingReveal(text: string, { from = 0, onProgress }: StreamingRevealOptions = {}): { shown: number; fadeFrom: number } {
  const reduced = usePrefersReducedMotion();
  const start = Math.min(Math.max(from, 0), text.length);
  const position = useRef(start);
  const shownRef = useRef(start);
  const marks = useRef<{ at: number; from: number }[]>([]);
  const textRef = useRef(text);
  const progressRef = useRef(onProgress);
  const [view, setView] = useState({ shown: start, fadeFrom: start });
  useEffect(() => {
    textRef.current = text;
    progressRef.current = onProgress;
  });
  useEffect(() => {
    if (reduced) {
      position.current = shownRef.current = text.length;
      marks.current = [];
      progressRef.current?.(text.length, text.length);
      return;
    }
    let frame = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const current = textRef.current;
      position.current = advanceReveal(position.current, current.length, now - last);
      last = now;
      const previous = Math.min(shownRef.current, current.length);
      const shown = revealCut(current, position.current);
      if (shown > previous) marks.current.push({ at: now, from: previous });
      marks.current = marks.current.filter((mark) => now - mark.at < FADE_MS && mark.from < shown);
      const fadeFrom = marks.current[0]?.from ?? shown;
      shownRef.current = shown;
      setView((v) => (v.shown === shown && v.fadeFrom === fadeFrom ? v : { shown, fadeFrom }));
      progressRef.current?.(shown, current.length);
      frame = shown < current.length || marks.current.length ? requestAnimationFrame(tick) : 0;
    };
    frame = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(frame); };
  }, [text, reduced]);
  if (reduced) return { shown: text.length, fadeFrom: text.length };
  const shown = Math.min(view.shown, text.length);
  return { shown, fadeFrom: Math.min(view.fadeFrom, shown) };
}

