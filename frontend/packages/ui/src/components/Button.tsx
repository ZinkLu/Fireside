import { useId } from "react";
import type { ButtonHTMLAttributes, ReactNode, Ref } from "react";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** Action priority. Defaults to raised. */
  variant?: "primary" | "ghost" | "danger";
  size?: "sm" | "lg";
  /** Square, icon-only button. */
  icon?: boolean;
  /** Estimated cost displayed next to the button. */
  cost?: string;
  loading?: boolean;
  /** Disabled reason used for the tooltip and accessible description. */
  disabledReason?: string;
  children?: ReactNode;
  ref?: Ref<HTMLButtonElement>;
}

export function Button({ variant, size, icon, cost, loading, disabledReason, disabled, children, type = "button", title, className, ...rest }: ButtonProps) {
  const reasonId = useId();
  const isDisabled = disabled === true || loading === true || Boolean(disabledReason);
  const classes = ["fs-btn", variant ? `fs-btn--${variant}` : undefined, size ? `fs-btn--${size}` : undefined, icon ? "fs-btn--icon" : undefined, className].filter(Boolean).join(" ");
  const label = <>{children}{cost ? <span className="fs-btn__cost">{cost}</span> : null}</>;

  return (
    <><button type={type} disabled={isDisabled} title={disabledReason ?? title} aria-busy={loading ? true : undefined} data-variant={variant} className={classes} {...rest} aria-describedby={[rest["aria-describedby"], disabledReason ? reasonId : undefined].filter(Boolean).join(" ") || undefined}>
      {loading ? <><span className="fs-btn__pending-label">{label}</span><span className="fs-spinner" aria-hidden="true" /></> : label}
    </button>{disabledReason ? <span id={reasonId} className="fs-disabled-reason">{disabledReason}</span> : null}</>
  );
}
