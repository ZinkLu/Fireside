import type { Event } from "@fireside/api-client";
import { Button } from "@fireside/ui";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { eventWindow } from "./virtualWindow";

export function VirtualEvents({ events, renderEvent, follow }: { events: Event[]; renderEvent: (event: Event) => ReactNode; follow: boolean }) {
  const viewport = useRef<HTMLDivElement>(null);
  const nodes = useRef(new Map<string, HTMLDivElement>());
  const [sizes, setSizes] = useState(new Map<string, number>());
  const [position, setPosition] = useState({ top: 0, height: 600, following: follow });
  const range = useMemo(() => eventWindow(events.map((event) => sizes.get(event.id) ?? 104), position.top, position.height), [events, position.top, position.height, sizes]);
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const observer = new ResizeObserver((entries) => {
      setSizes((previous) => {
        const next = new Map(previous);
        let changed = false;
        for (const entry of entries) {
          const id = (entry.target as HTMLElement).dataset.eventId;
          if (id && next.get(id) !== entry.contentRect.height) { next.set(id, entry.contentRect.height); changed = true; }
        }
        return changed ? next : previous;
      });
    });
    for (const node of nodes.current.values()) observer.observe(node);
    return () => { observer.disconnect(); };
  }, [range.start, range.end, events]);
  useEffect(() => {
    if (follow && position.following && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight;
  }, [events.length, follow, position.following, sizes]);
  return <><div className="script-event-window" ref={viewport} role="region" aria-label="本幕演出内容" tabIndex={0} onScroll={(event) => {
    const element = event.currentTarget;
    setPosition({ top: element.scrollTop, height: element.clientHeight, following: element.scrollHeight - element.scrollTop - element.clientHeight < 64 });
  }}>
    <div aria-hidden style={{ height: range.before }} />
    {events.slice(range.start, range.end).map((event) => <div className="script-virtual-row" data-event-id={event.id} key={event.id} ref={(node) => { if (node) nodes.current.set(event.id, node); else nodes.current.delete(event.id); }}>{renderEvent(event)}</div>)}
    <div aria-hidden style={{ height: range.after }} />
  </div>{follow && !position.following ? <Button onClick={() => { if (viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight; }}>回到最新内容</Button> : null}</>;
}
