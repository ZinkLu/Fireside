import { useState, type ReactNode } from "react";

/** Native disclosure with keyboard, screen reader, and browser expansion support. */
export function Disclosure({ label, children, className, lazy = false }: { label: ReactNode; children: ReactNode; className?: string; lazy?: boolean }) {
  const [open, setOpen] = useState(false);

  return (
    <details onToggle={lazy ? event => { setOpen(event.currentTarget.open); } : undefined} className={className ? `fs-disclosure ${className}` : "fs-disclosure"}>
      <summary className="fs-disclosure__summary">{label}</summary>
      <div className="fs-disclosure__body">{!lazy || open ? children : null}</div>
    </details>
  );
}
