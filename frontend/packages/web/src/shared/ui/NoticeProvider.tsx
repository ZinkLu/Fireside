import { Button } from "@fireside/ui";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { NoticeContext, type Notice, type Notify } from "./notice";
import { useMediaQuery } from "./useMediaQuery";

let seq = 0;
const durations = { info: 4000, success: 4000, warning: 6000, danger: 8000 };

function NoticeItem({ notice, close, remove }: { notice: Notice; close: (id: number) => void; remove: (id: number) => void }) {
  const canHover = useMediaQuery("(hover: hover)");
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const clock = useRef({ notice, remaining: 0 });
  useEffect(() => {
    if (notice.exiting) {
      const timer = setTimeout(() => { remove(notice.id); }, 140);

      return () => { clearTimeout(timer); };
    }

    const duration = notice.options.duration ?? durations[notice.tone];

    if (duration === "sticky") return;

    if (clock.current.notice !== notice || clock.current.remaining === 0) clock.current = { notice, remaining: duration };

    if (hovered || focused) return;
    const started = performance.now();
    const timer = setTimeout(() => { close(notice.id); }, clock.current.remaining);

    return () => { clearTimeout(timer); clock.current.remaining = Math.max(1, clock.current.remaining - (performance.now() - started)); };
  }, [notice, hovered, focused, close, remove]);

  return <div className={`notice${notice.exiting ? " is-exiting" : ""}`} data-tone={notice.tone} data-notice-key={notice.options.key}
    role={notice.tone === "warning" || notice.tone === "danger" ? "alert" : "status"}
    onMouseEnter={() => { if (canHover) setHovered(true); }} onMouseLeave={() => { setHovered(false); }}
    onFocus={() => { setFocused(true); }} onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false); }}>
    {notice.options.key === "connection" && notice.tone === "warning" ? <span className="notice-spinner" aria-hidden="true" /> : null}
    <span className="notice-text">{notice.text}</span>
    {notice.options.action ? <Button onClick={notice.options.action.onClick}>{notice.options.action.label}</Button> : null}
    <Button className="notice-close" aria-label="关闭提示" onClick={() => { close(notice.id); }}>×</Button>
  </div>;
}

/** Stable keys replace a notice in place, including its timer, without replaying entry motion. */
export function NoticeProvider({ children }: { children: ReactNode }) {
  const [list, setList] = useState<Notice[]>([]);
  const close = useCallback((id: number) => { setList(items => items.map(item => item.id === id ? { ...item, exiting: true } : item)); }, []);
  const remove = useCallback((id: number) => { setList(items => items.filter(item => item.id !== id)); }, []);

  const notify = useCallback<Notify>((text, tone = "info", options = {}) => {
    const id = ++seq;
    setList(items => {
      const existing = items.find(item => options.key ? item.options.key === options.key : item.text === text);

      if (existing) return options.key ? items.map(item => item.id === existing.id ? { id: item.id, text, tone, options } : item) : items;

      return [...items.slice(-2), { id, text, tone, options }];
    });
  }, []);

  const dismiss = useCallback((key: string) => { setList(items => items.map(item => item.options.key === key ? { ...item, exiting: true } : item)); }, []);
  const value = useMemo(() => ({ notify, dismiss }), [notify, dismiss]);

  return <NoticeContext.Provider value={value}>
    <div className="notice-stack" role="region" aria-label="通知">{list.map(notice => <NoticeItem key={notice.id} notice={notice} close={close} remove={remove} />)}</div>
    {children}
  </NoticeContext.Provider>;
}
