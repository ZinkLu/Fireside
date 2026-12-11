import { useRef, useState, type KeyboardEvent } from "react";
import { boundaryChoice, matchChoice, moveChoice } from "./choiceNavigation";
import { useFieldAria } from "./fieldContext";
import { Icon } from "./Icon";
import { useActiveChoice, useChoiceLabel, useChoicePopover } from "./useChoicePopover";
import "./choice.css";

export interface SelectOption<V extends string = string> {
  value: V;
  label: string;
  disabled?: boolean;
}

export interface SelectProps<V extends string = string> {
  value: V | "";
  options: SelectOption<V>[];
  onChange: (value: V) => void;
  placeholder?: string;
  disabled?: boolean;
  id?: string;
  className?: string;
  triggerClassName?: string;
  "aria-label"?: string;
  "aria-labelledby"?: string;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean;
}

export function Select<V extends string>({ value, options, onChange, placeholder, disabled = false, className, triggerClassName, ...rest }: SelectProps<V>) {
  const { containerRef, anchorRef, popoverRef, listId, open, show, close, onToggle } = useChoicePopover<HTMLButtonElement>(disabled);
  const [active, setActive] = useState(-1);
  const typeahead = useRef({ text: "", at: 0 });

  const items: SelectOption<V | "">[] = placeholder !== undefined && !options.some((option) => option.value === "")
    ? [{ value: "", label: placeholder }, ...options] : options;

  const selectedIndex = items.findIndex((option) => option.value === value);
  const selected = selectedIndex >= 0 ? items.at(selectedIndex) : undefined;
  useChoiceLabel(anchorRef, rest["aria-label"], rest["aria-labelledby"]);
  useActiveChoice(popoverRef, open, active);
  const aria = useFieldAria(rest["aria-describedby"], rest["aria-invalid"]);
  const initial = selectedIndex >= 0 && !selected?.disabled ? selectedIndex : boundaryChoice(items);
  const openAt = (index = initial) => { setActive(index); show(); };

  const commit = (index: number) => {
    const option = index >= 0 ? items.at(index) : undefined;

    if (!option || option.disabled) return;
    // The existing Select API permits an empty placeholder value for callers that opt into it.
    // SAFETY: option is SelectOption<V | "">; the only value outside V is the synthesized "" placeholder entry, which callers opted into through the placeholder prop.
    onChange(option.value as V);
    close();
    anchorRef.current?.focus({ preventScroll: true });
  };

  const keyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.nativeEvent.isComposing || event.altKey && event.key !== "ArrowDown") return;

    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      typeahead.current.text = "";

      if (open) setActive(moveChoice(items, active, event.key === "ArrowDown" ? 1 : -1));
      else openAt(initial >= 0 ? initial : boundaryChoice(items, event.key === "ArrowUp"));
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      openAt(boundaryChoice(items, event.key === "End"));
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();

      if (open) commit(active); else openAt();
    } else if (event.key === "Tab") {
      if (open) { if (active >= 0) commit(active); else close(); }
    } else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      const now = Date.now();
      const previous = now - typeahead.current.at < 700 ? typeahead.current.text : "";
      const repeated = previous.length === 1 && previous === event.key;
      const text = repeated ? event.key : previous + event.key;
      typeahead.current = { text, at: now };
      const match = matchChoice(items, text, text.length === 1 ? active : active - 1);

      if (match >= 0) openAt(match);
    }
  };

  return <span ref={containerRef} className={`fs-select-wrap${open ? " is-open" : ""}${className ? ` ${className}` : ""}`}>
    <button {...rest} {...aria} ref={anchorRef} type="button" className={`fs-input fs-select${triggerClassName ? ` ${triggerClassName}` : ""}`} role="combobox" aria-haspopup="listbox" aria-controls={listId} aria-expanded={open} aria-activedescendant={open && active >= 0 ? `${listId}-${String(active)}` : undefined} disabled={disabled} onKeyDown={keyDown} onClick={() => { if (open) close(); else openAt(); }}>
      <span className={`fs-select__value${selected ? "" : " is-placeholder"}`}>{selected?.label ?? placeholder ?? "请选择"}</span>
      <Icon name="chevron" size={14} />
    </button>
    <div ref={popoverRef} id={listId} popover="manual" role="listbox" className="fs-menu" aria-label={rest["aria-label"] ?? "选项"} onToggle={onToggle} onPointerDown={(event) => { event.preventDefault(); }}>
      {items.length ? items.map((option, index) => <div key={option.value} id={`${listId}-${String(index)}`} role="option" aria-selected={option.value === value} aria-disabled={option.disabled === true ? true : undefined} data-choice-index={index} data-value={option.value} data-active={index === active || undefined} className={`fs-menu__item${index === active ? " is-active" : ""}`} onPointerMove={() => { if (!option.disabled) setActive(index); }} onClick={(event) => { event.preventDefault(); commit(index); }}>
        <span>{option.label}</span><span className="fs-menu__check" aria-hidden="true"><Icon name="check" size={15} weight="fill" /></span>
      </div>) : <p className="fs-menu__empty">没有可选内容</p>}
    </div>
  </span>;
}
