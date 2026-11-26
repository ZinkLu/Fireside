import { useContext, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ThemeStyleContext } from "../motion/themeContext";
import { registerModalLayer } from "./modalLayers";
import "../styles/interaction-boundary.css";

/** Temporarily blocks the workspace and its portals while retaining their mounted state. */
export function InteractionBoundary({ label, children }: { label: string; children: ReactNode }) {
  const themeStyle = useContext(ThemeStyleContext);
  const ref = useRef<HTMLDivElement>(null);
  const [previous] = useState(() => document.activeElement instanceof HTMLElement ? document.activeElement : null);
  useLayoutEffect(() => {
    const element = ref.current;

    if (!element) return;
    const release = registerModalLayer(element, true);
    const focusable = () => Array.from(element.querySelectorAll<HTMLElement>('a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'));
    const initial = focusable();

    if (initial.length) initial[0].focus({ preventScroll: true });
    else element.focus({ preventScroll: true });

    const keydown = (event: KeyboardEvent) => {
      // Hidden dialogs and global shortcuts must not react while the workspace is blocked.
      event.stopImmediatePropagation();

      if (event.key !== "Tab") return;
      const items = focusable();

      if (!items.length) { event.preventDefault(); element.focus();

 return; }

      const firstItem = items[0];
      const lastItem = items[items.length - 1];
      const active = document.activeElement;

      if (event.shiftKey && (active === firstItem || active === element)) { event.preventDefault(); lastItem.focus(); }
      else if (!event.shiftKey && (active === lastItem || active === element)) { event.preventDefault(); firstItem.focus(); }
    };

    window.addEventListener("keydown", keydown, true);

    return () => {
      window.removeEventListener("keydown", keydown, true);
      release();
      // The portal is removed after layout cleanup; wait until its hiding rule no longer applies.
      queueMicrotask(() => {
        if (previous?.isConnected && !previous.closest("[inert]")) previous.focus({ preventScroll: true });
      });
    };
  }, [previous]);

  return createPortal(<div ref={ref} className="fs-interaction-boundary" style={themeStyle} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1}>{children}</div>, document.body);
}
