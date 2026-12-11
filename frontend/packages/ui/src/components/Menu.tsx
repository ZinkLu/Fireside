import { useEffect, useRef, type KeyboardEvent, type ReactNode } from "react";
import { boundaryChoice, matchChoice, moveChoice } from "./choiceNavigation";
import { useChoicePopover } from "./useChoicePopover";
import "./choice.css";
import "../styles/menu.css";

export interface MenuItem { key: string; label: string; onSelect: () => void; disabled?: boolean; danger?: boolean }

export interface MenuProps {
  label: string;
  items: readonly MenuItem[];
  children?: ReactNode;
  disabled?: boolean;
  /** Keep the trigger background transparent during hover and while open. */
  quiet?: boolean;
  triggerClassName?: string;
  className?: string;
}

/** A keyboard menu kept in its theme scope; the popover top layer escapes clipping. */
export function Menu({ label, items, children = "⋯", disabled, quiet = false, className, triggerClassName }: MenuProps) {
  const { containerRef, anchorRef, popoverRef, listId, open, show, close, onToggle } = useChoicePopover<HTMLButtonElement>(disabled);
  const typeahead = useRef({ text: "", at: 0 });
  const focusItem = (index: number) => { popoverRef.current?.querySelector<HTMLElement>(`[data-choice-index="${String(index)}"]`)?.focus(); };
  const showAt = (index: number) => { show(); requestAnimationFrame(() => { focusItem(index); }); };
  const dismiss = () => { close(); anchorRef.current?.focus({ preventScroll: true }); };

  useEffect(() => {
    if (!open) return;
    const panel = popoverRef.current;
    const anchor = anchorRef.current;

    return () => { if (panel?.contains(document.activeElement)) anchor?.focus({ preventScroll: true }); };
  }, [open, anchorRef, popoverRef]);

  const keyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.nativeEvent.isComposing) return;
    const active = document.activeElement;
    const current = active instanceof HTMLElement ? Number(active.dataset.choiceIndex ?? -1) : -1;
    let next = -1;

    if (event.key === "ArrowDown" || event.key === "ArrowUp") next = moveChoice(items, current, event.key === "ArrowDown" ? 1 : -1);
    else if (event.key === "Home" || event.key === "End") next = boundaryChoice(items, event.key === "End");
    else if (event.key === "Escape") {
      event.preventDefault();
      dismiss();

      return;
    }
    else if (event.key === "Tab") {
      close();

      return;
    }
    else if (event.key.length === 1 && event.key !== " " && !event.ctrlKey && !event.metaKey && !event.altKey) {
      const previous = Date.now() - typeahead.current.at < 700 ? typeahead.current.text : "";
      const text = previous === event.key ? event.key : previous + event.key;
      typeahead.current = { text, at: Date.now() };
      next = matchChoice(items, text, current);
    }

    if (next >= 0) { event.preventDefault(); focusItem(next); }
  };

  return <span ref={containerRef} className={`fs-menu-trigger-wrap${className ? ` ${className}` : ""}`}>
    <button type="button" ref={anchorRef} className={`fs-btn fs-btn--ghost fs-menu-trigger ${triggerClassName ?? ""} ${children === "⋯" ? "fs-btn--icon" : "fs-menu-trigger--text"}${quiet ? " fs-menu-trigger--quiet" : ""}`} aria-label={label} title={label} aria-haspopup="menu" aria-expanded={open} aria-controls={listId} disabled={disabled}
      onClick={() => { if (open) dismiss(); else showAt(boundaryChoice(items)); }}
      onKeyDown={event => { if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); showAt(boundaryChoice(items, event.key === "ArrowUp")); } }}>{children}</button>
    <div ref={popoverRef} id={listId} popover="manual" role="menu" aria-label={label} className="fs-menu" onToggle={onToggle} onKeyDown={keyDown}>
      {items.map((item, index) => <button key={item.key} type="button" role="menuitem" tabIndex={-1} data-choice-index={index} disabled={item.disabled} className={`fs-menu__item${item.danger ? " fs-menu__item--danger" : ""}`}
        onClick={() => { dismiss(); item.onSelect(); }}>{item.label}</button>)}
    </div>
  </span>;
}
