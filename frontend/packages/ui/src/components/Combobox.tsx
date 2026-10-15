import { useState, type KeyboardEvent } from "react";
import { boundaryChoice, moveChoice } from "./choiceNavigation";
import { useFieldAria } from "./fieldContext";
import { useActiveChoice, useChoiceLabel, useChoicePopover } from "./useChoicePopover";
import "./choice.css";

export interface ComboboxOption {
  value: string;
  label: string;
  description?: string;
  disabled?: boolean;
}
export interface ComboboxProps {
  value: string;
  onChange: (value: string) => void;
  options: ComboboxOption[];
  placeholder?: string;
  disabled?: boolean;
  emptyText?: string;
  "aria-label"?: string;
}

/** Editable combobox: typing remains valid even when the value is absent from the catalog. */
export function Combobox({ value, onChange, options, placeholder, disabled = false, emptyText = "没有匹配项，可继续输入。", "aria-label": ariaLabel }: ComboboxProps) {
  const { containerRef, anchorRef, popoverRef, listId, open, show, close, onToggle } = useChoicePopover<HTMLInputElement>(disabled);
  const [active, setActive] = useState(-1);
  const [browseAll, setBrowseAll] = useState(false);
  const query = browseAll ? "" : value.trim().toLocaleLowerCase();
  const items = options.filter((option) => `${option.value} ${option.label} ${option.description ?? ""}`.toLocaleLowerCase().includes(query));
  useChoiceLabel(anchorRef, ariaLabel);
  useActiveChoice(popoverRef, open, active);
  const aria = useFieldAria();
  const commit = (index: number) => {
    const option = index >= 0 ? items.at(index) : undefined;
    if (!option || option.disabled) return;
    onChange(option.value);
    close();
    anchorRef.current?.focus({ preventScroll: true });
  };
  const keyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (open) setActive(moveChoice(items, active, event.key === "ArrowDown" ? 1 : -1));
      else { setActive(boundaryChoice(items, event.key === "ArrowUp")); show(); }
    } else if (event.key === "Enter" && open && active >= 0) {
      event.preventDefault();
      commit(active);
    } else if (event.key === "Tab") close();
  };
  return <span ref={containerRef} className={`fs-combobox${open ? " is-open" : ""}`}>
    <input {...aria} ref={anchorRef} type="text" role="combobox" className="fs-combobox-input" value={value} onChange={(event) => { onChange(event.target.value); setBrowseAll(false); setActive(-1); show(); }} onFocus={() => { setBrowseAll(false); setActive(-1); show(); }} onKeyDown={keyDown} disabled={disabled} placeholder={placeholder} aria-label={ariaLabel} aria-autocomplete="list" aria-haspopup="listbox" aria-controls={listId} aria-expanded={open} aria-activedescendant={open && active >= 0 && items.at(active) ? `${listId}-${String(active)}` : undefined} autoComplete="off" spellCheck={false} />
    <button type="button" className="fs-combobox-toggle" tabIndex={-1} aria-hidden="true" aria-label="显示可选项" disabled={disabled} onPointerDown={(event) => { event.preventDefault(); }} onClick={(event) => { event.preventDefault(); if (open) close(); else { anchorRef.current?.focus({ preventScroll: true }); setBrowseAll(true); setActive(-1); show(); } }}><svg className="fs-choice-chevron" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="m4 6 4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg></button>
    <div ref={popoverRef} id={listId} popover="manual" role="listbox" className="fs-choice-popover fs-combobox-popover" aria-label={ariaLabel ?? "可选项"} onToggle={onToggle} onPointerDown={(event) => { event.preventDefault(); }}>
      {items.length ? items.map((option, index) => <div key={option.value} id={`${listId}-${String(index)}`} role="option" aria-selected={option.value === value} aria-disabled={option.disabled === true ? true : undefined} data-choice-index={index} data-value={option.value} data-active={index === active || undefined} className="fs-choice-option" onPointerMove={() => { if (!option.disabled) setActive(index); }} onClick={(event) => { event.preventDefault(); commit(index); }}><span className="fs-choice-option-label">{option.label}{option.description ? <small>{option.description}</small> : null}</span><svg className="fs-choice-check" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="m3 8 3 3 7-7" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg></div>) : <p className="fs-choice-empty" role="status">{emptyText}</p>}
    </div>
  </span>;
}
