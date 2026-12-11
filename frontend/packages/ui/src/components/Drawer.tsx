import type { ReactNode } from "react";
import { ModalSurface } from "./ModalSurface";

export interface DrawerProps {
  open: boolean;
  title?: ReactNode;
  onClose: () => void;
  children?: ReactNode;
  closeLabel?: string;
  fill?: boolean;
  side?: "right" | "bottom";
}

/** Drawer reuses the same focus and dismissal behavior as Dialog. */
export function Drawer({ open, title, onClose, children, fill, closeLabel = "收起", side = "bottom" }: DrawerProps) {
  return <ModalSurface open={open} title={title} onClose={onClose} closeLabel={closeLabel} drawer drawerFill={fill} drawerSide={side}>{children}</ModalSurface>;
}
