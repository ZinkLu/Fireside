import type { ReactNode } from "react";

export interface DrawerProps {
  open: boolean;
  title?: ReactNode;
  onClose: () => void;
  children?: ReactNode;
  closeLabel?: string;
}

/** 简单的条件面板。 */
export function Drawer({ open, title, onClose, children, closeLabel = "收起" }: DrawerProps) {
  if (!open) return null;
  return (
    <aside role="complementary">
      <header>
        {title ? <h3>{title}</h3> : null}
        <button type="button" onClick={onClose}>
          {closeLabel}
        </button>
      </header>
      {children}
    </aside>
  );
}
