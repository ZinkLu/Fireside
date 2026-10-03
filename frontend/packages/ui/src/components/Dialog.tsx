import { useEffect, useId, useRef, type ReactNode } from "react";

export interface DialogProps {
  open: boolean;
  title?: ReactNode;
  onClose: () => void;
  children?: ReactNode;
  footer?: ReactNode;
  closeLabel?: string;
}

/** 原生 <dialog> 模态：Esc 关闭、焦点陷阱由浏览器提供。 */
export function Dialog({ open, title, onClose, children, footer, closeLabel = "关闭" }: DialogProps) {
  const titleId = useId();
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) el.showModal();
    if (!open && el.open) el.close();
  }, [open]);
  return (
    <dialog aria-labelledby={title ? titleId : undefined} ref={ref} onClose={onClose} onCancel={onClose}>
      {open ? (
        <>
          <header>
            {title ? <h2 id={titleId}>{title}</h2> : null}
            <button type="button" onClick={onClose}>
              {closeLabel}
            </button>
          </header>
          <div>{children}</div>
          {footer ? <footer>{footer}</footer> : null}
        </>
      ) : null}
    </dialog>
  );
}
