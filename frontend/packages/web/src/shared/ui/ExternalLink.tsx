import type { ReactNode } from "react";
import { Icon } from "./Icon";

/** A link that leaves the app: the icon marks it visually, the hidden note for assistive technology. */
export function ExternalLink({ href, children, className }: { href: string; children: ReactNode; className?: string }) {
  return <a className={className ? `external-link ${className}` : "external-link"} href={href} target="_blank" rel="noopener noreferrer" title="在新标签页打开">
    {children}<Icon name="external" size={14} /><span className="sr-only">（在新标签页打开）</span>
  </a>;
}
