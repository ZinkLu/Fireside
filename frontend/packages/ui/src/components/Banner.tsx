import type { ReactNode } from "react";

export interface BannerProps {
  tone?: "muted" | "danger" | "success" | "warning" | "info";
  children?: ReactNode;
  action?: ReactNode;
}

export function Banner({ tone = "info", children, action }: BannerProps) {
  return (
    <div role={tone === "danger" ? "alert" : "status"} data-tone={tone}>
      {children} {action}
    </div>
  );
}
