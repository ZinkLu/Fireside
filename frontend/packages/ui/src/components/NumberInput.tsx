import { useRef, type InputHTMLAttributes } from "react";
import { Button } from "./Button";
import { useFieldAria } from "./fieldContext";
import "../styles/number-input.css";

export interface NumberInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value" | "type"> {
  value: string;
  onChange: (value: string) => void;
}

export function NumberInput({ value, onChange, className = "", disabled, readOnly, min, max, step = 1, ...props }: NumberInputProps) {
  const input = useRef<HTMLInputElement>(null);
  const aria = useFieldAria(props["aria-describedby"], props["aria-invalid"]);
  const lower = min === undefined ? -Infinity : Number(min);
  const upper = max === undefined ? Infinity : Number(max);
  const number = value === "" ? NaN : Number(value);
  const change = (direction: number) => {
    const element = input.current;
    if (!element) return;
    if (step === "any") {
      const next = Math.min(upper, Math.max(lower, (Number.isFinite(number) ? number : 0) + direction));
      onChange(String(Number(next.toFixed(10))));
    } else {
      // Match keyboard stepping, including empty values and values between step intervals.
      element.stepUp(direction);
      onChange(element.value);
    }
  };
  return <span className={`fs-number-input ${className}`}>
    <input {...props} {...aria} ref={input} type="number" inputMode="decimal" value={value} disabled={disabled} readOnly={readOnly} min={min} max={max} step={step} onChange={(event) => { onChange(event.target.value); }} />
    {/* Pointer helpers only: the spinbutton steps with arrow keys, and hidden buttons stay out of the Field label's name. */}
    <span className="fs-number-actions" aria-hidden="true"><Button tabIndex={-1} aria-label="增加数值" disabled={disabled === true || readOnly === true || number >= upper} onClick={() => { change(1); }}><svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true"><path d="M8 3v10M3 8h10" /></svg></Button><Button tabIndex={-1} aria-label="减少数值" disabled={disabled === true || readOnly === true || number <= lower} onClick={() => { change(-1); }}><svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true"><path d="M3 8h10" /></svg></Button></span>
  </span>;
}
