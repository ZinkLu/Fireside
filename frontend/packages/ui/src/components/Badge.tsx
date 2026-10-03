import type { ReactNode } from "react";

export function Badge({ children }: { children?: ReactNode }) {
  return <span className="fs-badge">{children}</span>;
}
