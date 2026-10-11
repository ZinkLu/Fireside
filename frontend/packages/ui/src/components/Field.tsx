import { useId, type ReactNode } from "react";

export interface FieldProps {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  /**
   * For option sets (MultiCheck, RadioGroup, compound pickers). A wrapping label would
   * forward clicks on its text to the first option, so groups are named with role=group.
   */
  group?: boolean;
  children: ReactNode;
}

export function Field({ label, hint, error, group = false, children }: FieldProps) {
  const labelId = useId();
  return (
    <div className="fs-field">
      {group
        ? <div className="fs-field-group" role="group" aria-labelledby={labelId}><span id={labelId}>{label}</span>{children}</div>
        : <label><span>{label}</span> {children}</label>}
      {hint ? <div><small>{hint}</small></div> : null}
      {error ? <div role="alert">{error}</div> : null}
    </div>
  );
}
