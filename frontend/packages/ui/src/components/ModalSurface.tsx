import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Button } from "./Button";
import "../styles/modal.css";

const stack: HTMLElement[] = [];
const inertBefore = new Map<HTMLElement, boolean>();
let overflowBefore = "";

function syncBackground() {
  const top = stack.at(-1);
  if (!top) {
    for (const [element, inert] of inertBefore) element.inert = inert;
    inertBefore.clear();
    document.body.style.overflow = overflowBefore;
    return;
  }
  for (const element of document.body.children) {
    if (!(element instanceof HTMLElement) || element.tagName === "SCRIPT" || element.tagName === "STYLE") continue;
    if (!inertBefore.has(element)) inertBefore.set(element, element.inert);
    element.inert = !element.contains(top);
  }
}

export interface ModalSurfaceProps {
  open: boolean;
  title?: ReactNode;
  onClose: () => void;
  children?: ReactNode;
  footer?: ReactNode;
  closeLabel?: string;
  drawer?: boolean;
}

export function ModalSurface({ open, ...props }: ModalSurfaceProps) {
  return open ? <MountedModalSurface {...props} /> : null;
}

function MountedModalSurface({ title, onClose, children, footer, closeLabel = "关闭", drawer = false }: Omit<ModalSurfaceProps, "open">) {
  // Capture the opener before child inputs receive React autoFocus during commit.
  const [previous] = useState(() => document.activeElement instanceof HTMLElement ? document.activeElement : null);
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  const initialFocus = useRef<HTMLElement | null>(null);
  // A text selection dragged out of the dialog ends with a click on the backdrop; only a press that starts there dismisses.
  const backdropPress = useRef(false);
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; }, [onClose]);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    if (!stack.length) overflowBefore = document.body.style.overflow;
    stack.push(element);
    document.body.style.overflow = "hidden";
    syncBackground();
    const focusable = () => [...element.querySelectorAll<HTMLElement>('a[href], button, input, textarea, select, [tabindex]')]
      .filter((item) => !item.matches(':disabled, [tabindex="-1"], [hidden]') && item.getClientRects().length > 0);
    const initial = document.activeElement instanceof HTMLElement && element.contains(document.activeElement)
      ? document.activeElement
      : initialFocus.current ?? element.querySelector<HTMLElement>('[autofocus], [data-autofocus]') ?? focusable().at(0) ?? element;
    initialFocus.current = initial;
    initial.focus({ preventScroll: true });
    const keydown = (event: KeyboardEvent) => {
      if (stack.at(-1) !== element || event.defaultPrevented) return;
      if (event.key === "Escape") { event.preventDefault(); close.current(); }
      if (event.key !== "Tab") return;
      const items = focusable();
      const first = items.at(0) ?? element;
      const last = items.at(-1) ?? element;
      if (event.shiftKey && (document.activeElement === first || !element.contains(document.activeElement))) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && (document.activeElement === last || !element.contains(document.activeElement))) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", keydown);
    return () => {
      document.removeEventListener("keydown", keydown);
      const index = stack.indexOf(element);
      if (index >= 0) stack.splice(index, 1);
      syncBackground();
      if (previous?.isConnected && !previous.closest("[inert]")) previous.focus({ preventScroll: true });
    };
  }, [previous]);
  return createPortal(<div
    className={`fs-modal-backdrop${drawer ? " is-drawer" : ""}`}
    onPointerDown={(event) => { backdropPress.current = event.target === event.currentTarget; }}
    onClick={(event) => {
      const pressed = backdropPress.current;
      backdropPress.current = false;
      if (pressed && event.target === event.currentTarget && stack.at(-1) === ref.current) onClose();
    }}
  >
    <div ref={ref} className={`fs-dialog${drawer ? " fs-drawer" : ""}`} role="dialog" aria-modal="true" aria-labelledby={title ? titleId : undefined} aria-label={title ? undefined : "详情"} tabIndex={-1}>
      <header>{title ? <h2 id={titleId} tabIndex={drawer ? -1 : undefined} data-autofocus={drawer || undefined}>{title}</h2> : null}<Button onClick={onClose}>{closeLabel}<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg></Button></header>
      <div className="fs-dialog-content">{children}</div>
      {footer ? <footer>{footer}</footer> : null}
    </div>
  </div>, document.body);
}
