import { useEffect, useRef, type RefObject } from "react";

interface TableDockMetricsOptions {
  /** Container receiving --script-scrollbar-w and --script-dock-h CSS custom properties. */
  host: RefObject<HTMLElement | null>;
  /** Transcript scroll container whose scrollbar width must be mirrored by the floating dock. */
  scroller: RefObject<HTMLElement | null>;
  /** Floating dock element whose height determines the transcript's bottom clearance. */
  dock: RefObject<HTMLElement | null>;
  /** When true, freeze --script-dock-h so hiding the dock never perturbs reading scroll geometry. */
  dockHidden: boolean;
}

function setMetricVar(el: HTMLElement, name: string, px: number) {
  el.style.setProperty(name, `${String(px)}px`);
}

function keepPinnedToBottom(el: HTMLElement) {
  if (el.scrollHeight > el.clientHeight) {
    el.scrollTop = el.scrollHeight - el.clientHeight;
  }
}

/** Keep the floating dock horizontally locked to the feed's speaker axis and reserve tail clearance below the feed. */
export function useTableDockMetrics({ host, scroller, dock, dockHidden }: TableDockMetricsOptions) {
  const hiddenRef = useRef(dockHidden);
  const lastDockHeight = useRef<number | null>(null);
  const lastScrollbarWidth = useRef<number | null>(null);

  useEffect(() => {
    hiddenRef.current = dockHidden;
  }, [dockHidden]);

  useEffect(() => {
    const hostEl = host.current;
    const scrollerEl = scroller.current;
    const dockEl = dock.current;

    if (!hostEl || !scrollerEl || !dockEl) return;

    const sync = () => {
      const scrollbarWidth = Math.max(0, Math.round(scrollerEl.offsetWidth - scrollerEl.clientWidth));

      if (scrollbarWidth !== lastScrollbarWidth.current) {
        lastScrollbarWidth.current = scrollbarWidth;
        setMetricVar(hostEl, "--script-scrollbar-w", scrollbarWidth);
      }

      if (hiddenRef.current) return;

      const nextHeight = Math.ceil(dockEl.getBoundingClientRect().height);

      if (nextHeight <= 0 || nextHeight === lastDockHeight.current) return;

      const prevGap = scrollerEl.scrollHeight - scrollerEl.clientHeight - scrollerEl.scrollTop;
      const wasAtBottom = prevGap <= 24;
      lastDockHeight.current = nextHeight;
      setMetricVar(hostEl, "--script-dock-h", nextHeight);

      if (wasAtBottom) keepPinnedToBottom(scrollerEl);
    };

    sync();

    const observer = new ResizeObserver(sync);
    observer.observe(hostEl);
    observer.observe(scrollerEl);
    observer.observe(dockEl);

    if (scrollerEl.firstElementChild) observer.observe(scrollerEl.firstElementChild);

    return () => { observer.disconnect(); };
  }, [dock, host, scroller]);
}
