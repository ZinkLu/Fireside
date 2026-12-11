import { Fragment, useContext, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Icon, type IconName } from "@fireside/ui";
import { isTopModalLayer, registerModalLayer, ThemeStyleContext } from "@fireside/ui/primitives";
import { splitHighlight } from "./quickOpenHighlight";
import "../styles/quick-open.css";

export interface QuickOpenItem {
  id: string;
  label: string;
  /** Secondary text showing the folder or matching excerpt. */
  detail?: string;
  icon?: IconName;
  /** Adjacent items in the same group share a heading. */
  group?: string;
}

export interface QuickOpenProps {
  open: boolean;
  onClose: () => void;
  query: string;
  onQueryChange: (query: string) => void;
  /** Caller-filtered results for the current query. */
  items: readonly QuickOpenItem[];
  onPick: (id: string) => void;
  label: string;
  placeholder?: string;
  emptyText?: ReactNode;
}

function Highlighted({ text, query }: { text: string; query: string }) {
  const spans = splitHighlight(text, query);

  return (
    <>
      {spans.map((span, idx) => (
        span.hit
          ? <mark key={idx} data-testid="quick-open-match" className="fs-quick-open__match">{span.text}</mark>
          : <Fragment key={idx}>{span.text}</Fragment>
      ))}
    </>
  );
}

/** Filter as the user types. Arrow keys select, Enter opens, and Escape closes. */
export function QuickOpen({ open, ...props }: QuickOpenProps) {
  return open ? <QuickOpenPanel {...props} /> : null;
}

function QuickOpenPanel({ onClose, query, onQueryChange, items, onPick, label, placeholder, emptyText = "没有找到" }: Omit<QuickOpenProps, "open">) {
  const themeStyle = useContext(ThemeStyleContext);
  const [previous] = useState(() => document.activeElement instanceof HTMLElement ? document.activeElement : null);
  const panel = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  const [active, setActive] = useState(0);
  const [visibleCount, setVisibleCount] = useState(100);
  const current = Math.min(active, items.length - 1);

  useEffect(() => {
    const element = panel.current;

    if (!element) return;
    const release = registerModalLayer(element);
    input.current?.focus();

    return () => {
      release();

      if (previous?.isConnected && !previous.closest("[inert]")) previous.focus({ preventScroll: true });
    };
  }, [previous]);

  useEffect(() => {
    panel.current?.querySelector(`[data-index="${String(current)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [current]);

  const keyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) return;

    if (event.key === "ArrowDown") setActive(Math.min(current + 1, items.length - 1));
    else if (event.key === "ArrowUp") setActive(Math.max(current - 1, 0));
    else if (event.key === "Enter") {
      const item = items.at(current);

      if (item) onPick(item.id);
    } else if (event.key === "Escape") onClose();
    else return;
    event.preventDefault();
  };

  return createPortal(
    <div
      className="fs-scrim fs-quick-open-scrim"
      style={themeStyle}
      onPointerDown={(event) => { if (event.target === event.currentTarget && isTopModalLayer(panel.current)) onClose(); }}
    >
      <div ref={panel} className="fs-quick-open" role="dialog" aria-modal="true" aria-label={label}>
        <div className="fs-quick-open__field">
          <Icon name="search" size={17} />
          <input
            ref={input}
            type="text"
            role="combobox"
            aria-label={label}
            aria-expanded="true"
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={items.length ? `${listId}-${String(current)}` : undefined}
            placeholder={placeholder}
            value={query}
            onChange={(event) => { onQueryChange(event.target.value); setActive(0); setVisibleCount(100); }}
            onKeyDown={keyDown}
          />
          <kbd className="fs-kbd">Esc</kbd>
        </div>
        <ul id={listId} role="listbox" aria-label={label} className="fs-quick-open__list" onScroll={event => {
          const list = event.currentTarget;

          if (visibleCount < items.length && list.scrollTop + list.clientHeight >= list.scrollHeight - list.clientHeight) {
            setVisibleCount(count => count + 100);
          }
        }}>
          {items.length === 0 ? <li role="presentation" className="fs-quick-open__empty">{emptyText}</li> : null}
          {items.slice(0, Math.max(visibleCount, current + 1)).map((item, index) => {
            const previousGroup = index > 0 ? items[index - 1].group : undefined;

            return (
            <Fragment key={`${item.group ?? ""}:${item.id}`}>
              {item.group && item.group !== previousGroup
                ? <li role="presentation" className="fs-quick-open__group">{item.group}</li>
                : null}
              <li
                id={`${listId}-${String(index)}`}
                role="option"
                aria-selected={index === current}
                data-index={index}
                className="fs-quick-open__item"
                onPointerMove={() => { if (index !== current) setActive(index); }}
                onClick={() => { onPick(item.id); }}
              >
                {item.icon ? <Icon name={item.icon} size={16} /> : null}
                <span className="fs-quick-open__label"><Highlighted text={item.label} query={query} /></span>
                {item.detail ? <span className="fs-quick-open__detail"><Highlighted text={item.detail} query={query} /></span> : null}
              </li>
            </Fragment>
            );
          })}
        </ul>
        <footer data-testid="quick-open-help" className="fs-quick-open__foot" aria-hidden="true">
          <span><kbd className="fs-kbd">↑</kbd><kbd className="fs-kbd">↓</kbd> 移动</span>
          <span className="fs-quick-open__sep">·</span>
          <span><kbd className="fs-kbd">↵</kbd> 打开</span>
          <span className="fs-quick-open__sep">·</span>
          <span><kbd className="fs-kbd">Esc</kbd> 关闭</span>
        </footer>
      </div>
    </div>,
    document.body,
  );
}
