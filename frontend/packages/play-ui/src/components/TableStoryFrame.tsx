import type { MouseEventHandler, ReactNode, Ref } from "react";

interface TableStoryFrameProps {
  host: Ref<HTMLElement>;
  scroller: Ref<HTMLDivElement>;
  dockRef: Ref<HTMLDivElement>;
  phone?: boolean;
  view?: "stream" | "immersive";
  away: boolean;
  art?: ReactNode;
  dock: ReactNode;
  cue: ReactNode;
  onFeedClick: MouseEventHandler<HTMLElement>;
  children: ReactNode;
}

/** Story layout shared by the live table and the offline preview, with controlled feed and dock slots. */
export function TableStoryFrame({ host, scroller, dockRef, phone = false, view, away, art, dock, cue, onFeedClick, children }: TableStoryFrameProps) {
  const immersive = view === "immersive";
  const columns = phone ? "fs-phone__stage" : "fs-col fs-col--main";
  const style = view ? `${columns} fs-story-surface${immersive ? " fs-story--immersive" : ""}` : columns;

  return (
    <section ref={host} data-testid="story-surface" data-layout={phone ? "phone" : "desktop"} data-view={view} className={style} aria-label="故事">
      {art}
      <div ref={scroller} className={phone ? "fs-phone__feed" : "fs-read"} role="region" aria-label={immersive ? "此刻的故事" : "这一局的记录"}
        aria-keyshortcuts={view ? immersive ? "PageUp" : "PageDown" : undefined} tabIndex={view ? 0 : -1} onClick={onFeedClick}>
        <div data-testid="story-lines" className={`${phone ? "fs-phone__col" : "fs-read__col"} table-feed`} aria-live={view ? "polite" : undefined}>
          {children}
        </div>
      </div>
      <div ref={dockRef} data-testid="story-dock" className={`${phone ? "fs-phone__dock" : "fs-dock"}${away ? " is-away" : ""}`}
        aria-hidden={away || undefined} inert={away || undefined}>
        <div className={phone ? "fs-phone__dock-col" : "fs-dock__col"}>{dock}</div>
      </div>
      {cue}
    </section>
  );
}
