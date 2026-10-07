import { useId, useState, type ReactNode } from "react";
import { Button } from "./Button";
import "../styles/collapsible.css";

export interface CollapsibleProps {
  summary: ReactNode;
  children?: ReactNode;
  defaultOpen?: boolean;
  className?: string;
  unmountWhenClosed?: boolean;
}

export function Collapsible({ summary, children, defaultOpen = false, className = "", unmountWhenClosed = false }: CollapsibleProps) {
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <section className={`fs-collapsible ${className}`} data-open={open ? "true" : "false"}>
      <Button className="fs-collapsible-trigger" aria-expanded={open} aria-controls={id} onClick={() => { setOpen(!open); }}><span className="fs-collapsible-label">{summary}</span><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="m9 5 7 7-7 7" /></svg></Button>
      <div className="fs-collapsible-content" id={id} hidden={!open}>{open || !unmountWhenClosed ? children : null}</div>
    </section>
  );
}
