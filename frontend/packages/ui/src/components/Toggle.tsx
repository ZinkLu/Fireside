import type { ReactNode } from "react";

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
  return (
    <label className="fs-toggle">
      <input type="checkbox" role="switch" checked={checked} disabled={disabled === true || locked === true} onChange={(e) => { onChange(e.target.checked); }} />
      {label}
      {description ? <small> {description}</small> : null}
    </label>
  );
}
