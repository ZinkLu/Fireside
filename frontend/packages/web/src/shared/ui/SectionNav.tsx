import { Button } from "@fireside/ui";
import type { ReactNode } from "react";

export interface SectionNavItem<K extends string> {
  key: K;
  label: ReactNode;
  description?: ReactNode;
  /** Stable id, so a section region can be labelled by its navigation entry. */
  id?: string;
  controls?: string;
}

/** Vertical category navigation used by settings-style layouts; collapses to a wrapped row on narrow screens. */
export function SectionNav<K extends string>({ label, items, value, onChange }: {
  label: string; items: readonly SectionNavItem<K>[]; value: K; onChange: (key: K) => void;
}) {
  return <nav className="settings-nav" aria-label={label}>
    {items.map((item) => <Button key={item.key} id={item.id} aria-pressed={item.key === value} aria-controls={item.controls} onClick={() => { onChange(item.key); }}>
      <strong>{item.label}</strong>{item.description ? <small>{item.description}</small> : null}
    </Button>)}
  </nav>;
}
