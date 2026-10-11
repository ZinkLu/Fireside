import { useId } from "react";
import type { ButtonHTMLAttributes, ReactNode } from "react";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** 按钮旁的花费，如 "约 ¥0.11" */
  cost?: string;
  loading?: boolean;
  /** 不可点的原因（作为 title 与辅助技术描述呈现）。 */
  disabledReason?: string;
  children?: ReactNode;
}

export function Button({ cost, loading, disabledReason, disabled, children, type = "button", title, ...rest }: ButtonProps) {
  const reasonId = useId();
  const isDisabled = disabled === true || loading === true || Boolean(disabledReason);
  return (
    <><button type={type} disabled={isDisabled} title={disabledReason ?? title} aria-busy={loading ? true : undefined} {...rest} aria-describedby={[rest["aria-describedby"], disabledReason ? reasonId : undefined].filter(Boolean).join(" ") || undefined}>
      {children}
      {cost ? <span className="button-cost">{cost}</span> : null}
      {loading ? "…" : null}
    </button>{disabledReason ? <span id={reasonId} className="fs-disabled-reason">{disabledReason}</span> : null}</>
  );
}
