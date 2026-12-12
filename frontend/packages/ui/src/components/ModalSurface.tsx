import { useContext, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ThemeStyleContext } from "../motion/themeContext";
import { Button } from "./Button";
import { Icon } from "./Icon";
import { isTopModalLayer, registerModalLayer } from "./modalLayers";
import "../styles/modal.css";

export interface ModalSurfaceProps {
  open: boolean;
  title?: ReactNode;
  onClose: () => void;
  children?: ReactNode;
  footer?: ReactNode;
  closeLabel?: string;
  drawer?: boolean;
  drawerFill?: boolean;
  /** Drawer edge. The mobile reference panel opens from the bottom by default. */
  drawerSide?: "right" | "bottom";
  /** Use the wider dialog for tasks such as import and editing. */
  wide?: boolean;
}

export function ModalSurface({ open, ...props }: ModalSurfaceProps) {
  return open ? <MountedModalSurface {...props} /> : null;
}

function MountedModalSurface({ title, onClose, children, footer, closeLabel = "关闭", drawer = false, drawerFill, drawerSide = "bottom", wide = false }: Omit<ModalSurfaceProps, "open">) {
  // Capture the opener before child inputs receive React autoFocus during commit.
  const [previous] = useState(() => document.activeElement instanceof HTMLElement ? document.activeElement : null);
  const themeStyle = useContext(ThemeStyleContext);
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  const initialFocus = useRef<HTMLElement | null>(null);
  const backdropPress = useRef(false);
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; }, [onClose]);
  useEffect(() => {
    const element = ref.current;

    if (!element) return;
    const release = registerModalLayer(element);

    const focusable = () => [...element.querySelectorAll<HTMLElement>('a[href], button, input, textarea, select, [tabindex]')]
      .filter((item) => !item.matches(':disabled, [tabindex="-1"], [hidden]') && item.getClientRects().length > 0);

    const initial = document.activeElement instanceof HTMLElement && element.contains(document.activeElement)
      ? document.activeElement
      : initialFocus.current ?? element.querySelector<HTMLElement>('[autofocus], [data-autofocus]') ?? focusable().at(0) ?? element;

    initialFocus.current = initial;

    if (isTopModalLayer(element)) initial.focus({ preventScroll: true });

    const keydown = (event: KeyboardEvent) => {
      if (!isTopModalLayer(element) || event.defaultPrevented) return;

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
      release();

      if (previous?.isConnected && !previous.closest("[inert]")) previous.focus({ preventScroll: true });
    };
  }, [previous]);

  const closeButton = <Button variant="ghost" icon aria-label={closeLabel} onClick={onClose}><Icon name="close" size={18} /></Button>;

  if (drawer) {
    return createPortal(
      <div className="fs-scrim" style={themeStyle} data-drawer
        onPointerDown={(event) => { backdropPress.current = event.target === event.currentTarget; }}
        onClick={(event) => {
          const pressed = backdropPress.current;
          backdropPress.current = false;

          if (pressed && event.target === event.currentTarget && isTopModalLayer(ref.current)) onClose();
        }}
      >
        <div ref={ref} className={`fs-drawer fs-drawer--${drawerSide}`} role="dialog" aria-modal="true" aria-labelledby={title ? titleId : undefined} aria-label={title ? undefined : "详情"} tabIndex={-1}>
          {drawerSide === "bottom" ? <span className="fs-drawer__grip" aria-hidden="true" /> : null}
          <div className="fs-drawer__head"><h2 id={title ? titleId : undefined}>{title}</h2>{closeButton}</div>
          <div className={drawerFill ? "fs-drawer__body fs-drawer__body--fill" : "fs-drawer__body"}>{children}</div>
        </div>
      </div>, document.body);
  }

  return createPortal(
    <div className="fs-scrim" style={themeStyle}
      onPointerDown={(event) => { backdropPress.current = event.target === event.currentTarget; }}
      onClick={(event) => {
        const pressed = backdropPress.current;
        backdropPress.current = false;

        if (pressed && event.target === event.currentTarget && isTopModalLayer(ref.current)) onClose();
      }}
    >
      <div ref={ref} className={`fs-dialog${wide ? " fs-dialog--wide" : ""}`} role="dialog" aria-modal="true" aria-labelledby={title ? titleId : undefined} aria-label={title ? undefined : "详情"} tabIndex={-1}>
        <div className="fs-dialog__head"><h2 id={title ? titleId : undefined} className="fs-dialog__title">{title}</h2>{closeButton}</div>
        <div className="fs-dialog__body">{children}</div>
        {footer ? <div className="fs-dialog__foot">{footer}</div> : null}
      </div>
    </div>, document.body);
}
