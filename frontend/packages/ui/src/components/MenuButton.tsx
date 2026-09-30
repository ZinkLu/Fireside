import { useEffect, useRef, useState } from "react";

export interface MenuItem {
  label: string;
  hint?: string;
  onSelect: () => void;
}

export interface MenuGroup {
  title: string;
  items: MenuItem[];
}

export interface MenuButtonProps {
  label: string;
  groups: MenuGroup[];
}

/** 带下拉菜单的按钮（导出的各种格式）。 */
export function MenuButton({ label, groups }: MenuButtonProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  return (
    <div className="ty-menu" ref={rootRef}>
      <button type="button" onClick={() => setOpen((v) => !v)}>
        {label} ▾
      </button>
      {open && (
        <div className="ty-menu-list" role="menu">
          {groups.map((g) => (
            <div key={g.title} className="ty-menu-group">
              <div className="ty-menu-title">{g.title}</div>
              {g.items.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  role="menuitem"
                  className="ty-select-option"
                  onClick={() => {
                    setOpen(false);
                    item.onSelect();
                  }}
                >
                  <span>{item.label}</span>
                  {item.hint && <span className="ty-select-hint">{item.hint}</span>}
                </button>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
