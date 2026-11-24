import type { ReactNode } from "react";
import { Icon } from "./Icon";

export interface ExternalLinkProps {
  href: string;
  children: ReactNode;
  className?: string;
}

/** Indicate an external link and announce that it opens in a new tab. */
export function ExternalLink({ href, children, className }: ExternalLinkProps) {
  return (
    <a
      className={className ? `external-link ${className}` : "external-link"}
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title="在新标签页打开"
    >
      {children}
      <Icon name="external" size={14} />
      <span className="sr-only">（在新标签页打开）</span>
    </a>
  );
}
