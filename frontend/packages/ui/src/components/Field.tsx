import { useId, useMemo, type ReactNode } from "react";
import { FieldContext, type FieldAria } from "./fieldContext";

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

/** Label, hint and error for one control; the control picks up the hint, error and invalid state via context. */
export function Field({ label, hint, error, group = false, children }: FieldProps) {
  const id = useId();
  const labelId = `${id}label`;
  const hintId = hint ? `${id}hint` : undefined;
  const errorId = error ? `${id}error` : undefined;
  const describedBy = [hintId, errorId].filter((value) => value !== undefined).join(" ") || undefined;
  const invalid = Boolean(error);
  // In a group the description belongs to the group element, not to every option inside it.
  const aria = useMemo<FieldAria>(() => (group ? { invalid } : { describedBy, invalid }), [group, describedBy, invalid]);

  return (
    <div className="fs-field">
      <FieldContext.Provider value={aria}>
        {group
          ? <div className="fs-field__group" role="group" aria-labelledby={labelId} aria-describedby={describedBy}><span id={labelId} className="fs-field__label">{label}</span>{children}</div>
          : <label><span className="fs-field__label">{label}</span> {children}</label>}
      </FieldContext.Provider>
      {hint ? <div id={hintId} className="fs-field__hint">{hint}</div> : null}
      {error ? <div id={errorId} role="alert" className="fs-field__error">{error}</div> : null}
    </div>
  );
}
