import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type RefObject } from "react";

/** Keep the menu in its theme scope while the Popover top layer escapes clipping and modal boundaries. */
export function useChoicePopover<T extends HTMLElement>(disabled = false, side: "bottom" | "right" = "bottom") {
  const containerRef = useRef<HTMLSpanElement>(null);
  const anchorRef = useRef<T>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const listId = useId();

  const position = useCallback(() => {
    const anchor = anchorRef.current;
    const panel = popoverRef.current;

    if (!anchor || !panel) return;
    const viewport = window.visualViewport;
    const viewportLeft = viewport?.offsetLeft ?? 0;
    const viewportTop = viewport?.offsetTop ?? 0;
    const viewportWidth = viewport?.width ?? window.innerWidth;
    const viewportHeight = viewport?.height ?? window.innerHeight;
    const rect = anchor.getBoundingClientRect();

    if (rect.bottom < viewportTop || rect.top > viewportTop + viewportHeight) {
      if (panel.matches(":popover-open")) panel.hidePopover();

      return;
    }

    const margin = 8;
    const gap = 6;
    panel.style.minWidth = side === "right" ? "0px" : `${String(Math.min(rect.width, viewportWidth - margin * 2))}px`;
    panel.style.maxWidth = `${String(Math.min(460, viewportWidth - margin * 2))}px`;

    if (side === "right") {
      panel.style.maxHeight = `${String(viewportHeight - margin * 2)}px`;
      const size = panel.getBoundingClientRect();
      const right = rect.right + gap;
      const fitsRight = right + size.width <= viewportLeft + viewportWidth - margin;
      const left = fitsRight ? right : rect.left - size.width - gap;
      panel.style.left = `${String(Math.max(viewportLeft + margin, left))}px`;
      panel.style.top = `${String(Math.max(viewportTop + margin, Math.min(rect.top, viewportTop + viewportHeight - size.height - margin)))}px`;
      panel.dataset.placement = fitsRight ? "right" : "left";

      return;
    }

    const below = viewportTop + viewportHeight - rect.bottom - gap - margin;
    const above = rect.top - viewportTop - gap - margin;
    const desired = Math.min(panel.scrollHeight + 2, 320);
    const upwards = below < desired && above > below;
    const available = Math.max(48, upwards ? above : below);
    panel.style.maxHeight = `${String(Math.min(320, available))}px`;
    const size = panel.getBoundingClientRect();
    const left = Math.max(viewportLeft + margin, Math.min(rect.left, viewportLeft + viewportWidth - size.width - margin));
    const top = upwards ? Math.max(viewportTop + margin, rect.top - size.height - gap) : Math.max(viewportTop + margin, rect.bottom + gap);
    panel.style.left = `${String(left)}px`;
    panel.style.top = `${String(top)}px`;
    panel.dataset.placement = upwards ? "above" : "below";
  }, [side]);

  const close = useCallback(() => {
    const panel = popoverRef.current;

    if (panel?.matches(":popover-open")) panel.hidePopover();
    setOpen(false);
  }, []);

  const show = useCallback(() => {
    const panel = popoverRef.current;

    if (disabled || !panel) return;

    if (!panel.matches(":popover-open")) panel.showPopover();
    position();
    setOpen(true);
  }, [disabled, position]);

  useEffect(() => {
    if (!open) return;
    const contains = (target: EventTarget | null) => target instanceof Node && (containerRef.current?.contains(target) ?? false);
    const pointerDown = (event: PointerEvent) => { if (!contains(event.target)) close(); };
    const focusIn = (event: FocusEvent) => { if (!contains(event.target)) close(); };

    const keyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.isComposing) return;
      event.preventDefault();
      event.stopPropagation();
      close();
    };

    document.addEventListener("pointerdown", pointerDown, true);
    document.addEventListener("focusin", focusIn, true);
    document.addEventListener("keydown", keyDown, true);
    document.addEventListener("scroll", position, true);
    window.addEventListener("resize", position);
    window.visualViewport?.addEventListener("resize", position);
    window.visualViewport?.addEventListener("scroll", position);
    const observer = new ResizeObserver(position);

    if (anchorRef.current) observer.observe(anchorRef.current);

    if (popoverRef.current) observer.observe(popoverRef.current);

    return () => {
      document.removeEventListener("pointerdown", pointerDown, true);
      document.removeEventListener("focusin", focusIn, true);
      document.removeEventListener("keydown", keyDown, true);
      document.removeEventListener("scroll", position, true);
      window.removeEventListener("resize", position);
      window.visualViewport?.removeEventListener("resize", position);
      window.visualViewport?.removeEventListener("scroll", position);
      observer.disconnect();
    };
  }, [open, close, position]);

  useLayoutEffect(() => {
    if (disabled && popoverRef.current?.matches(":popover-open")) popoverRef.current.hidePopover();
  }, [disabled]);

  const onToggle = () => { setOpen(popoverRef.current?.matches(":popover-open") ?? false); };

  return { containerRef, anchorRef, popoverRef, listId, open, show, close, onToggle };
}

/** Field uses an implicit label; name only its text, excluding the menu's option labels. */
export function useChoiceLabel<T extends HTMLElement>(ref: RefObject<T | null>, explicitLabel?: string, explicitLabelledBy?: string) {
  const id = useId();
  useLayoutEffect(() => {
    const control = ref.current;

    if (!control || explicitLabel || explicitLabelledBy) return;
    const label = control.closest("label");
    const text = label?.querySelector(":scope > span");

    if (!(text instanceof HTMLElement)) return;

    if (!text.id) text.id = `${id}-label`;
    control.setAttribute("aria-labelledby", text.id);

    return () => { if (control.getAttribute("aria-labelledby") === text.id) control.removeAttribute("aria-labelledby"); };
  }, [ref, explicitLabel, explicitLabelledBy, id]);
}

export function useActiveChoice(ref: RefObject<HTMLDivElement | null>, open: boolean, index: number) {
  useLayoutEffect(() => {
    if (!open || index < 0) return;
    ref.current?.querySelector(`[data-choice-index="${String(index)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [ref, open, index]);
}
