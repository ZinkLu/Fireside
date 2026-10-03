import type { ReactNode } from "react";

export interface FieldProps {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  children: ReactNode;
}

export function Field({ label, hint, error, children }: FieldProps) {
  return (
    <div className="fs-field">
      <label>
        <span>{label}</span> {children}
      </label>
      {hint ? <div><small>{hint}</small></div> : null}
      {error ? <div role="alert">{error}</div> : null}
    </div>
  );
}
