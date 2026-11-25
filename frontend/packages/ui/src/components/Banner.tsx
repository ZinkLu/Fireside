import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export interface BannerProps {
  tone?: "muted" | "danger" | "success" | "warning" | "info";
  children?: ReactNode;
  action?: ReactNode;
}

const ICON_NAME: Readonly<Record<NonNullable<BannerProps["tone"]>, IconName>> = {
  muted: "info",
  info: "info",
  warning: "alert",
  danger: "alert-circle",
  success: "check-circle",
};

export function Banner({ tone = "info", children, action }: BannerProps) {
  const extra = tone === "muted" ? "fs-banner--muted" : tone === "info" ? "" : `fs-banner--${tone}`;

  return (
    <div role={tone === "danger" ? "alert" : "status"} className={extra ? `fs-banner ${extra}` : "fs-banner"}>
      <Icon name={ICON_NAME[tone]} size={18} weight="fill" />
      <div className="fs-banner__body">{children}</div>
      {action ? <div className="fs-banner__action">{action}</div> : null}
    </div>
  );
}
