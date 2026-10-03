import { useEffect, useId, useRef, type ReactNode } from "react";

export interface DrawerProps {
  open: boolean;
  title?: ReactNode;
  onClose: () => void;
  children?: ReactNode;
  closeLabel?: string;
}

/** Modal drawer shares the browser's focus trap and restores focus to its trigger. */
export function Drawer({ open, title, onClose, children, closeLabel = "收起" }: DrawerProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) el.showModal();
    if (!open && el.open) el.close();
  }, [open]);
  return <dialog ref={ref} className="fs-drawer" aria-labelledby={title ? titleId : undefined} aria-label={title ? undefined : "详情"} onClose={onClose} onCancel={onClose}>{open ? <><header>{title ? <h2 id={titleId}>{title}</h2> : null}<button type="button" onClick={onClose}>{closeLabel}</button></header><div>{children}</div></> : null}</dialog>;
}
