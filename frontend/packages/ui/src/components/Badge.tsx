import type { ReactNode } from "react";

export function Badge({ children, tone = "accent" }: { children?: ReactNode; tone?: "accent" | "muted" | "danger" | "success" | "warning" | "info" }) {
  return <span className={`fs-badge fs-badge-${tone}`}>{children}</span>;
}
