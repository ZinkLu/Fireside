import { Fragment, useEffect, useRef, type ReactNode } from "react";
import { Button } from "./Button";

export interface SectionNavItem<K extends string> {
  key: K;
  label: ReactNode;
  description?: ReactNode;
  group?: string;
  id?: string;
  controls?: string;
}

export interface SectionNavProps<K extends string> {
  label: string;
  items: readonly SectionNavItem<K>[];
  value: K;
  onChange: (key: K) => void;
}

/** Vertical section navigation becomes a horizontally scrollable bar on narrow screens. */
export function SectionNav<K extends string>({ label, items, value, onChange }: SectionNavProps<K>) {
  const entries = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const list = entries.current;

    if (!list) return;

    const revealSelection = () => {
      const selected = list.querySelector<HTMLButtonElement>('button[aria-pressed="true"]');

      if (!selected || list.scrollWidth <= list.clientWidth) return;
      const itemBox = selected.getBoundingClientRect();
      const listBox = list.getBoundingClientRect();

      if (itemBox.left < listBox.left) list.scrollLeft += itemBox.left - listBox.left;
      else if (itemBox.right > listBox.right) list.scrollLeft += itemBox.right - listBox.right;
    };

    revealSelection();
    const observer = new ResizeObserver(revealSelection);
    observer.observe(list);

    return () => {
      observer.disconnect();
    };
  }, [value]);

  return (
    <nav className="settings-nav" aria-label={label}>
      <span className="settings-nav-caption" aria-hidden="true">
        {label}
      </span>
      <div className="settings-nav-items" ref={entries}>
        {items.map((item, index) => (
          <Fragment key={item.key}>
            {item.group && (index === 0 || items[index - 1]?.group !== item.group) ? (
              <span className="settings-nav-group">{item.group}</span>
            ) : null}
            <Button
              id={item.id}
              aria-pressed={item.key === value}
              aria-controls={item.controls}
              onClick={() => {
                onChange(item.key);
              }}
            >
              <strong>{item.label}</strong>
              {item.description ? <small>{item.description}</small> : null}
            </Button>
          </Fragment>
        ))}
      </div>
    </nav>
  );
}
