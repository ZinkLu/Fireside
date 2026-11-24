import type { ReactNode } from "react";
import { ModalSurface } from "./ModalSurface";

export interface DialogProps {
  open: boolean;
  title?: ReactNode;
  onClose: () => void;
  children?: ReactNode;
  footer?: ReactNode;
  closeLabel?: string;
  wide?: boolean;
}

/** Themed modal surface with shared focus, Escape and background isolation. */
export function Dialog({ open, title, onClose, children, footer, closeLabel = "关闭", wide = false }: DialogProps) {
  return <ModalSurface open={open} title={title} onClose={onClose} footer={footer} closeLabel={closeLabel} wide={wide}>{children}</ModalSurface>;
}
