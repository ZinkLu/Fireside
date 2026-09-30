export interface ToggleProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  disabled?: boolean;
}

/** 开关。裸 checkbox 只允许出现在本包内部——这里干脆不用，自绘。 */
export function Toggle({ checked, onChange, label, disabled = false }: ToggleProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      className={`ty-toggle ${checked ? "on" : ""}`}
      disabled={disabled}
      onClick={() => onChange(!checked)}
    >
      <span className="ty-toggle-track" aria-hidden>
        <span className="ty-toggle-thumb" />
      </span>
      {label}
    </button>
  );
}
