import { useId, useState, type ReactNode } from "react";
import { Button } from "./Button";
import { Icon } from "./Icon";
import "../styles/collapsible.css";

export interface CollapsibleProps extends React.ComponentPropsWithoutRef<"section"> {
  summary: ReactNode;
  triggerClassName?: string;
  children?: ReactNode;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  defaultOpen?: boolean;
  className?: string;
  unmountWhenClosed?: boolean;
}

export function Collapsible({ summary, children, triggerClassName, open: controlledOpen, onOpenChange, defaultOpen = false, className = "", unmountWhenClosed = false, ...attributes }: CollapsibleProps) {
  const [internalOpen, setInternalOpen] = useState(defaultOpen);
  const open = controlledOpen ?? internalOpen;
  const id = useId();

  return (
    <section {...attributes} className={`fs-collapsible ${className}`} data-open={open ? "true" : "false"}>
      <Button className={`fs-collapsible-trigger ${triggerClassName ?? ""}`} aria-expanded={open} aria-controls={id} onClick={() => {
        if (controlledOpen === undefined) setInternalOpen(!open);
        onOpenChange?.(!open);
      }}>
        <span className="fs-collapsible-label">{summary}</span>
        <Icon name="chevron" size={16} />
      </Button>
      <div className="fs-collapsible-content" id={id} aria-hidden={!open} inert={!open}>
        <div className="fs-collapsible-inner">
          {open || !unmountWhenClosed ? children : null}
        </div>
      </div>
    </section>
  );
}
