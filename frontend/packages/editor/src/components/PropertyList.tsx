import type { HTMLAttributes, ReactNode } from "react";
import "../styles/property-list.css";

export interface PropertyListProps {
  label: string;
  children: ReactNode;
  className?: string;
}

/** Document properties use inline labels and values with input outlines on hover or focus. */
export function PropertyList({ label, children, className }: PropertyListProps) {
  return <div role="group" aria-label={label} className={className ? `fs-props ${className}` : "fs-props"}>{children}</div>;
}

export interface PropertyRowProps extends Pick<HTMLAttributes<HTMLDivElement>, "onBlur" | "onKeyDown"> {
  name: ReactNode;
  children: ReactNode;
  /** Row actions appear on hover or focus. */
  actions?: ReactNode;
}

export function PropertyRow({ name, children, actions, ...events }: PropertyRowProps) {
  return (
    <div className="fs-props__row" {...events}>
      <div className="fs-props__name">{typeof name === "string" ? <span className="fs-props__label">{name}</span> : name}</div>
      <div className="fs-props__value">{children}</div>
      <div className="fs-props__actions">{actions}</div>
    </div>
  );
}
