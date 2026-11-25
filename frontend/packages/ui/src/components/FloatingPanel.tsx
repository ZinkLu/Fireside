import { useContext, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ThemeStyleContext } from "../motion/themeContext";
import { Button } from "./Button";
import "../styles/floating-panel.css";

interface Position { left: number; top: number }

function constrain(position: Position): Position {
  return { left: Math.max(8, Math.min(position.left, window.innerWidth - 120)), top: Math.max(8, Math.min(position.top, window.innerHeight - 80)) };
}

/** A movable, resizable desktop tool. Background editing and its focus remain available. */
export function FloatingPanel({ title, children, onClose, actions, expanded = false, docked = false }: { title: string; children: ReactNode; onClose: () => void; actions?: ReactNode; expanded?: boolean; docked?: boolean }) {
  const themeStyle = useContext(ThemeStyleContext);
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const handle = useRef<HTMLButtonElement>(null);
  const close = useRef(onClose);
  // Capture the opener before child inputs receive React autoFocus during commit.
  const [previous] = useState(() => document.activeElement instanceof HTMLElement ? document.activeElement : null);
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const [position, setPosition] = useState<Position>(() => constrain({ left: window.innerWidth - 588, top: 80 }));
  useEffect(() => { close.current = onClose; }, [onClose]);
  useEffect(() => {
    const element = panel.current;

    if (!element) return;

    if (!element.contains(document.activeElement)) {
      const initial = handle.current && !handle.current.disabled ? handle.current : heading.current;
      initial?.focus({ preventScroll: true });
    }

    const escape = (event: KeyboardEvent) => { if (event.key === "Escape" && !event.defaultPrevented && event.target instanceof Node && panel.current?.contains(event.target)) { event.preventDefault(); close.current(); } };
    const resize = () => { setPosition(constrain); };

    window.addEventListener("keydown", escape);
    window.addEventListener("resize", resize);

    return () => {
      window.removeEventListener("keydown", escape); window.removeEventListener("resize", resize);

      if (previous?.isConnected && !previous.closest("[inert]") && (!document.activeElement || document.activeElement === document.body || element.contains(document.activeElement))) previous.focus({ preventScroll: true });
    };
  }, [previous]);

  return createPortal(<div ref={panel} role="dialog" aria-labelledby={titleId} className={`fs-floating-panel${expanded ? " is-expanded" : docked ? " is-docked" : ""}`} style={expanded || docked ? themeStyle : { ...themeStyle, ...position }}>
    <header><h2 ref={heading} id={titleId} tabIndex={-1}>{title}</h2><Button ref={handle} className="fs-floating-drag" aria-label={`移动${title}`} title="拖动移动；方向键微调，Shift 加快" disabled={expanded || docked} onPointerDown={event => {
      if (event.button !== 0) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      drag.current = { x: event.clientX, y: event.clientY, ...position };
    }} onPointerMove={event => {
      if (drag.current) setPosition(constrain({ left: drag.current.left + event.clientX - drag.current.x, top: drag.current.top + event.clientY - drag.current.y }));
    }} onPointerUp={event => {
      drag.current = null;

      if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
    }} onPointerCancel={() => { drag.current = null; }} onKeyDown={event => {
      const step = event.shiftKey ? 40 : 10;
      const offset = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key];

      if (offset) { event.preventDefault(); setPosition(current => constrain({ left: current.left + offset[0], top: current.top + offset[1] })); }
    }}>移动</Button>{actions}<Button onClick={onClose}>收起</Button></header>
    <div className="fs-floating-content">{children}</div>
  </div>, document.body);
}
