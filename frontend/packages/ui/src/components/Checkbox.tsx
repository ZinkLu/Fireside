import type { ReactNode } from "react";
import { Icon } from "./Icon";
import { useFieldAria } from "./fieldContext";

export interface CheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label?: ReactNode;
  description?: ReactNode;
  indeterminate?: boolean;
  disabled?: boolean;
  "aria-label"?: string;
  className?: string;
  tone?: "paper";
}

/** True when a ReactNode is bare text, so it can serve as the accessible label. */
function isPlainString(node: ReactNode): node is string {
  return typeof node === "string";
}

export function Checkbox({ checked, onChange, label, description, indeterminate = false, disabled, tone, className = "", "aria-label": ariaLabel }: CheckboxProps) {
  const aria = useFieldAria();

  return <button {...aria} type="button" role="checkbox" aria-checked={indeterminate ? "mixed" : checked} aria-label={ariaLabel ?? (isPlainString(label) ? label : undefined)} disabled={disabled} className={["fs-check", tone && `fs-check--${tone}`, className].filter(Boolean).join(" ")} onClick={() => { onChange(indeterminate || !checked); }}>
    <span className="fs-check__box" aria-hidden="true">
      {(indeterminate || checked) && <Icon name={indeterminate ? "minus" : "check"} size={12} />}
    </span>
    {label || description ? <span className="fs-check__copy">{label}{description ? <small>{description}</small> : null}</span> : null}
  </button>;
}
