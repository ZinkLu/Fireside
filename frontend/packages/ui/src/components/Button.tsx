import type { ButtonHTMLAttributes, ReactNode } from "react";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** 按钮旁的花费，如 "约 ¥0.11" */
  cost?: string;
  loading?: boolean;
  /** 不可点的原因（以 title 呈现） */
  disabledReason?: string;
  children?: ReactNode;
}

export function Button({ cost, loading, disabledReason, disabled, children, type = "button", title, ...rest }: ButtonProps) {
  const isDisabled = disabled === true || loading === true || Boolean(disabledReason);
  return (
    <button type={type} disabled={isDisabled} title={disabledReason ?? title} aria-busy={loading ? true : undefined} {...rest}>
      {children}
      {cost ? ` · ${cost}` : null}
      {loading ? "…" : null}
    </button>
  );
}
