import type { ReactNode } from "react";
import { useFieldAria } from "./fieldContext";

export interface ToggleProps {
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: ReactNode;
  description?: ReactNode;
  disabled?: boolean;
  /** Disabled by a constraint. */
  locked?: boolean;
}

export function Toggle({ checked, onChange, label, description, disabled, locked }: ToggleProps) {
  const aria = useFieldAria();

  return (
    <button {...aria} type="button" className="fs-switch" role="switch" aria-checked={checked} disabled={disabled === true || locked === true} onClick={() => { onChange(!checked); }}>
      <span className="fs-switch__track" aria-hidden="true" />
      <span className="fs-switch__copy">{label}{description ? <small>{description}</small> : null}</span>
    </button>
  );
}
