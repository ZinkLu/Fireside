import { useId, useRef, type ReactNode } from "react";

export interface TabItem<K extends string = string> { key: K; label: ReactNode; hidden?: boolean }
export interface TabsProps<K extends string = string> { items: TabItem<K>[]; value: K; onChange: (key: K) => void; children?: ReactNode }

export function Tabs<K extends string>({ items, value, onChange, children }: TabsProps<K>) {
  const id = useId();
  const refs = useRef(new Map<K, HTMLButtonElement>());
  const visible = items.filter((item) => !item.hidden);
  return <div className="fs-tabs"><div role="tablist">{visible.map((item, index) => <button ref={(el) => { if (el) refs.current.set(item.key, el); else refs.current.delete(item.key); }} key={item.key} id={`${id}-${item.key}`} type="button" role="tab" aria-selected={item.key === value} aria-controls={`${id}-panel`} tabIndex={item.key === value ? 0 : -1} onClick={() => { onChange(item.key); }} onKeyDown={(event) => {
    let next: number;
    if (event.key === "ArrowRight") next = (index + 1) % visible.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + visible.length) % visible.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = visible.length - 1;
    else return;
    event.preventDefault();
    const target = visible.at(next);
    if (target) { onChange(target.key); refs.current.get(target.key)?.focus(); }
  }}>{item.label}</button>)}</div><div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-${value}`} tabIndex={0}>{children}</div></div>;
}
