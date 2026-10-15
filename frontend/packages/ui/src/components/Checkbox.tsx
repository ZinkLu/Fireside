import type { ReactNode } from "react";
import { useFieldAria } from "./fieldContext";
import "../styles/controls.css";

export interface CheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label?: ReactNode;
  indeterminate?: boolean;
  disabled?: boolean;
  "aria-label"?: string;
  className?: string;
}

export function Checkbox({ checked, onChange, label, indeterminate = false, disabled, className = "", "aria-label": ariaLabel }: CheckboxProps) {
  const aria = useFieldAria();
  return <button {...aria} type="button" role="checkbox" aria-checked={indeterminate ? "mixed" : checked} aria-label={ariaLabel ?? (typeof label === "string" ? label : undefined)} disabled={disabled} className={className ? `fs-checkbox ${className}` : "fs-checkbox"} onClick={() => { onChange(indeterminate || !checked); }}>
    <span className="fs-checkbox-mark" aria-hidden="true"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{indeterminate ? <path d="M4 8h8" /> : checked ? <path d="m3.5 8 3 3 6-6" /> : null}</svg></span>
    {label ? <span className="fs-checkbox-label">{label}</span> : null}
  </button>;
}
