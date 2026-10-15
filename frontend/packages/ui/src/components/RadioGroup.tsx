import { useRef, type ReactNode } from "react";
import { useFieldAria } from "./fieldContext";
import "../styles/controls.css";

export interface RadioGroupProps<V extends string = string> {
  value: V | "";
  options: { value: V; label: ReactNode; disabled?: boolean }[];
  onChange: (value: V) => void;
  "aria-label": string;
  className?: string;
  optionClassName?: string;
}

/** One tab stop per group; arrow keys move focus and selection together. */
export function RadioGroup<V extends string>({ value, options, onChange, className = "", optionClassName = "", "aria-label": ariaLabel }: RadioGroupProps<V>) {
  const group = useRef<HTMLDivElement>(null);
  const aria = useFieldAria();
  const selected = options.some((option) => option.value === value && !option.disabled);
  const first = options.find((option) => !option.disabled)?.value;
  return <div {...aria} ref={group} className={`fs-radio-group ${className}`} role="radiogroup" aria-label={ariaLabel}>
    {options.map((option) => <button key={option.value} type="button" role="radio" aria-checked={value === option.value} disabled={option.disabled} className={`fs-radio ${optionClassName}`} tabIndex={selected ? value === option.value ? 0 : -1 : first === option.value ? 0 : -1} onClick={() => { onChange(option.value); }} onKeyDown={(event) => {
      if (!["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const buttons = [...(group.current?.querySelectorAll<HTMLButtonElement>('button[role="radio"]:not(:disabled)') ?? [])];
      if (!buttons.length) return;
      const index = buttons.indexOf(event.currentTarget);
      const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : (index + (event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 1) + buttons.length) % buttons.length;
      buttons[next].focus();
      buttons[next].click();
    }}><span className="fs-radio-mark" aria-hidden="true" /><span className="fs-radio-label">{option.label}</span></button>)}
  </div>;
}
