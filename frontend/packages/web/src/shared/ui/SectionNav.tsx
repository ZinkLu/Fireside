import { Button } from "@fireside/ui";
import { Fragment, type ReactNode } from "react";

export interface SectionNavItem<K extends string> {
  key: K;
  label: ReactNode;
  description?: ReactNode;
  /** Consecutive items with the same group are listed under one small heading. */
  group?: string;
  /** Stable id, so a section region can be labelled by its navigation entry. */
  id?: string;
  controls?: string;
}

/** Vertical category navigation used by settings-style layouts; collapses to a wrapped row on narrow screens. */
export function SectionNav<K extends string>({ label, items, value, onChange }: {
  label: string; items: readonly SectionNavItem<K>[]; value: K; onChange: (key: K) => void;
}) {
  return <nav className="settings-nav" aria-label={label}>
    {items.map((item, index) => <Fragment key={item.key}>
      {item.group && (index === 0 || items[index - 1].group !== item.group) ? <span className="settings-nav-group">{item.group}</span> : null}
      <Button id={item.id} aria-pressed={item.key === value} aria-controls={item.controls} onClick={() => { onChange(item.key); }}>
        <strong>{item.label}</strong>{item.description ? <small>{item.description}</small> : null}
      </Button>
    </Fragment>)}
  </nav>;
}
