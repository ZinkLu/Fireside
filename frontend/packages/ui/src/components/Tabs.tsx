import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";

export interface TabItem<K extends string = string> { key: K; label: ReactNode; hidden?: boolean }

export interface TabsProps<K extends string = string> { items: TabItem<K>[]; value: K; onChange: (key: K) => void; children?: ReactNode; panel?: boolean }

interface InkBox {
  readonly x: number;
  readonly width: number;
}

export function Tabs<K extends string>({ items, value, onChange, children, panel = false }: TabsProps<K>) {
  const id = useId();
  const listRef = useRef<HTMLDivElement>(null);
  const refs = useRef(new Map<K, HTMLButtonElement>());
  const [ink, setInk] = useState<InkBox | null>(null);
  const [ready, setReady] = useState(false);
  const visible = items.filter((item) => !item.hidden);

  useEffect(() => {
    const raf = requestAnimationFrame(() => { setReady(true); });

    return () => { cancelAnimationFrame(raf); };
  }, []);

  useLayoutEffect(() => {
    const list = listRef.current;

    if (!list) return;

    const measure = () => {
      const active = refs.current.get(value);

      if (!active) {
        setInk(null);

        return;
      }

      const next: InkBox = { x: active.offsetLeft, width: active.offsetWidth };
      setInk((prev) => (prev?.x === next.x && prev.width === next.width ? prev : next));
    };

    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(list);

    return () => {
      observer.disconnect();
    };
  }, [value, visible.length]);

  useEffect(() => {
    const active = refs.current.get(value);
    const list = listRef.current;

    if (!active || !list) return;

    const revealSelection = () => {
      if (list.scrollWidth <= list.clientWidth) return;
      const tabBox = active.getBoundingClientRect();
      const listBox = list.getBoundingClientRect();

      // Reveal deep links and resized workspaces without moving the page's reading position.
      if (tabBox.left < listBox.left) list.scrollLeft += tabBox.left - listBox.left;
      else if (tabBox.right > listBox.right) list.scrollLeft += tabBox.right - listBox.right;
    };

    revealSelection();
    const observer = new ResizeObserver(revealSelection);
    observer.observe(list);

    return () => { observer.disconnect(); };
  }, [value]);

  return (
    <div className="fs-tabset">
      <div
        ref={listRef}
        className={`${panel ? "fs-tabs fs-tabs--panel" : "fs-tabs"}${ink ? " has-ink" : ""}`}
        role="tablist"
      >
        {visible.map((item, index) => (
          <button
            ref={(el) => { if (el) refs.current.set(item.key, el); else refs.current.delete(item.key); }}
            key={item.key}
            id={`${id}-${item.key}`}
            type="button"
            role="tab"
            className="fs-tab"
            aria-selected={item.key === value}
            aria-controls={`${id}-panel`}
            tabIndex={item.key === value ? 0 : -1}
            onClick={() => { onChange(item.key); }}
            onKeyDown={(event) => {
              let next: number;

              if (event.key === "ArrowRight") next = (index + 1) % visible.length;
              else if (event.key === "ArrowLeft") next = (index - 1 + visible.length) % visible.length;
              else if (event.key === "Home") next = 0;
              else if (event.key === "End") next = visible.length - 1;
              else return;
              event.preventDefault();
              const target = visible.at(next);

              if (target) { onChange(target.key); refs.current.get(target.key)?.focus(); }
            }}
          >
            {item.label}
          </button>
        ))}
        {ink ? (
          <span
            aria-hidden="true"
            className={`fs-tabs__ink${ready ? " is-ready" : ""}`}
            style={{ width: ink.width, transform: `translateX(${String(ink.x)}px)` }}
          />
        ) : null}
      </div>
      <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-${value}`} tabIndex={0} className="fs-tabpanel">
        {children !== undefined && children !== null ? <div key={value} className="fs-tabpanel__pane">{children}</div> : null}
      </div>
    </div>
  );
}
