import { useEffect, useRef, type ReactNode, type RefObject } from "react";
import { useChoicePopover } from "./useChoicePopover";
import "../styles/hover-card.css";

interface HoverCardTrigger {
  ref: RefObject<HTMLAnchorElement | null>;
  "aria-describedby"?: string;
}

export interface HoverCardProps {
  children: (trigger: HoverCardTrigger) => ReactNode;
  /** Mounted only while the preview is open. */
  content: () => ReactNode;
}

/** Read-only link preview, available on pointer hover and keyboard focus. */
export function HoverCard({ children, content }: HoverCardProps) {
  const { containerRef, anchorRef, popoverRef, listId, open, show, close, onToggle } = useChoicePopover<HTMLAnchorElement>(false, "right");
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const cancel = () => { clearTimeout(timer.current); };
  const dismiss = () => { cancel(); close(); };
  const reveal = () => { cancel(); show(); };

  useEffect(() => () => { clearTimeout(timer.current); }, []);

  useEffect(() => {
    if (!open || !anchorRef.current) return;

    const observer = new IntersectionObserver(entries => {
      if (!entries[0]?.isIntersecting) close();
    });

    observer.observe(anchorRef.current);

    return () => { observer.disconnect(); };
  }, [open, close, anchorRef]);

  return (
    <span
      ref={containerRef}
      className="fs-hover-card"
      onPointerEnter={event => {
        cancel();

        if (event.pointerType === "mouse" && !open) timer.current = setTimeout(show, 250);
      }}
      onPointerLeave={event => {
        cancel();

        if (!event.currentTarget.contains(document.activeElement)) timer.current = setTimeout(close, 150);
      }}
      onFocus={reveal}
      onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) dismiss(); }}
      onClick={dismiss}
      onKeyDown={event => { if (event.key === "Escape") dismiss(); }}
    >
      {children({ ref: anchorRef, "aria-describedby": open ? listId : undefined })}
      <div ref={popoverRef} id={listId} popover="manual" role="tooltip" className="fs-hover-card__panel" onToggle={onToggle}>
        {open ? content() : null}
      </div>
    </span>
  );
}
