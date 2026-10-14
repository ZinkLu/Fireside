import { useLayoutEffect, useRef, type ReactNode } from "react";

/** One measured writing surface, including mobile safe areas and the expanded composer. */
export function StageDock({ children, isAuthor }: { children: ReactNode; isAuthor: boolean }) {
  const root = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const element = root.current;
    const page = element?.closest<HTMLElement>(".stage-page");
    if (!element || !page) return;
    const update = () => { page.style.setProperty("--stage-dock-height", `${String(element.getBoundingClientRect().height)}px`); };
    const observer = new ResizeObserver(update);
    observer.observe(element);
    update();
    return () => { observer.disconnect(); page.style.removeProperty("--stage-dock-height"); };
  }, []);
  return <section ref={root} className="stage-dock" aria-label={isAuthor ? "创作" : "角色行动"}>{children}</section>;
}
