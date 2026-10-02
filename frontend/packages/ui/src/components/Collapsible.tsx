import type { ReactNode } from "react";

export interface CollapsibleProps {
  summary: ReactNode;
  children?: ReactNode;
  defaultOpen?: boolean;
}

export function Collapsible({ summary, children, defaultOpen }: CollapsibleProps) {
  return (
    <details open={defaultOpen}>
      <summary>{summary}</summary>
      {children}
    </details>
  );
}
