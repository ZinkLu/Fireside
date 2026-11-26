import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export type EmptyStateTone = "quiet" | "invite";

export interface EmptyStateProps {
  icon: IconName;
  title: string;
  tone?: EmptyStateTone;
  hint?: ReactNode;
  action?: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
  heading?: "h1" | "h2";
  className?: string;
}

export function EmptyState({
  icon,
  title,
  tone = "quiet",
  hint,
  action,
  children,
  actions,
  heading: Heading = "h2",
  className,
}: EmptyStateProps) {
  const body = hint ?? children;
  const cta = action ?? actions;
  const classes = ["empty-state", `empty-state--${tone}`, className].filter(Boolean).join(" ");

  return (
    <section className={classes} data-tone={tone}>
      <span className="empty-state-icon" aria-hidden="true">
        <Icon name={icon} size={24} />
      </span>
      <Heading className="empty-state-title">{title}</Heading>
      {body ? <p className="empty-state-hint">{body}</p> : null}
      {cta ? <div className="toolbar empty-state-action">{cta}</div> : null}
    </section>
  );
}
