import type { ReactNode } from "react";
import { useEffect } from "react";

export interface DialogProps {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}

/** 通用对话框。规范：禁用 window.confirm / window.alert（见本包 README）。 */
export function Dialog({ open, title, onClose, children, footer, wide = false }: DialogProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="ty-dialog-backdrop" onMouseDown={onClose}>
      <div className={`ty-dialog ${wide ? "wide" : ""}`} onMouseDown={(e) => e.stopPropagation()} role="dialog">
        <h3>{title}</h3>
        <div className="ty-dialog-body">{children}</div>
        {footer && <footer>{footer}</footer>}
      </div>
    </div>
  );
}
