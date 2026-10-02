import type { ReactNode } from "react";

export interface TabItem<K extends string = string> {
  key: K;
  label: ReactNode;
  hidden?: boolean;
}
export interface TabsProps<K extends string = string> {
  items: TabItem<K>[];
  value: K;
  onChange: (key: K) => void;
  children?: ReactNode;
}

export function Tabs<K extends string>({ items, value, onChange, children }: TabsProps<K>) {
  return (
    <div>
      <div role="tablist">
        {items
          .filter((i) => !i.hidden)
          .map((i) => (
            <button key={i.key} type="button" role="tab" aria-selected={i.key === value} disabled={i.key === value} onClick={() => { onChange(i.key); }}>
              {i.label}
            </button>
          ))}
      </div>
      <div role="tabpanel">{children}</div>
    </div>
  );
}
