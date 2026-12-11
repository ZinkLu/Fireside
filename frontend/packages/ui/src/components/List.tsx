import type { ReactNode } from "react";

export function List<T>({ items, render, itemKey, empty }: { items: T[]; render: (item: T) => ReactNode; itemKey: (item: T) => string; empty?: ReactNode }) {
  if (items.length === 0) return empty ? <p>{empty}</p> : null;

  return (
    <ul className="fs-list">
      {items.map((i) => (
        <li key={itemKey(i)}>{render(i)}</li>
      ))}
    </ul>
  );
}
