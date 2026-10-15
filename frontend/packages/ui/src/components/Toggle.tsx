import type { ReactNode } from "react";
import { useFieldAria } from "./fieldContext";
import "../styles/controls.css";

export interface ToggleProps {
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: ReactNode;
  description?: ReactNode;
  disabled?: boolean;
  /** 被约束关死 */
  locked?: boolean;
}

export function Toggle({ checked, onChange, label, description, disabled, locked }: ToggleProps) {
  const aria = useFieldAria();
  return (
    <button {...aria} type="button" className="fs-toggle" role="switch" aria-checked={checked} disabled={disabled === true || locked === true} onClick={() => { onChange(!checked); }}>
      <span className="fs-switch-track" aria-hidden="true"><span /></span>
      <span className="fs-switch-copy">{label}{description ? <small>{description}</small> : null}</span>
    </button>
  );
}
