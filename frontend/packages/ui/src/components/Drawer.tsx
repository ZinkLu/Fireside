import type { ReactNode } from "react";
import { ModalSurface } from "./ModalSurface";

export interface DrawerProps {
  open: boolean;
  title?: ReactNode;
  onClose: () => void;
  children?: ReactNode;
  closeLabel?: string;
}

/** Drawer reuses the same focus and dismissal behavior as Dialog. */
export function Drawer({ open, title, onClose, children, closeLabel = "收起" }: DrawerProps) {
  return <ModalSurface open={open} title={title} onClose={onClose} closeLabel={closeLabel} drawer>{children}</ModalSurface>;
}
