import {
  isBoolean,
  isJsonObject,
  isNumber,
  isString,
  isJsonValue,
  seatRoleLabels,
  type JsonValue,
} from "@fireside/domain";
import type { ReactNode } from "react";
import { documentLabel } from "./documentLabels";

export interface SheetSeat {
  name: string;
  role: keyof typeof seatRoleLabels;
  summary: string;
  body_markdown: string;
  state: readonly { key: string; value: unknown }[];
  state_fields?: readonly { key: string; group: string; kind: string }[];
  state_aliases?: Readonly<Record<string, string>>;
}

export interface SheetProps {
  seat: SheetSeat;
  avatar?: ReactNode;
  portrait?: ReactNode;
  markdown?: (source: string) => ReactNode;
}

export function SheetValue({ value }: { value: JsonValue }) {
  if (value === null) return <>—</>;

  if (isBoolean(value)) return <>{value ? "是" : "否"}</>;

  if (Array.isArray(value))
    return (
      <ul>
        {value.map((item, index) => (
          <li key={index}>
            <SheetValue value={isString(item) ? documentLabel(item) : item} />
          </li>
        ))}
      </ul>
    );

  if (isJsonObject(value))
    return (
      <details className="fs-values__object">
        <summary>{Object.keys(value).length} 项</summary>
        <SheetFields items={Object.entries(value).map(([key, entry]) => ({ key, value: entry }))} />
      </details>
    );

  return <>{isString(value) ? value.replace(/\[\[([^\]]+)\]\]/g, "$1") : value}</>;
}

export function SheetFields({
  items,
  fields,
  cols,
}: {
  items: SheetSeat["state"];
  fields?: SheetSeat["state_fields"];
  cols?: string;
}) {
  return (
    <dl className="fs-values" data-cols={cols}>
      {items.map(({ key, value }) => (
        <div
          key={key}
          data-kind={fields?.find((field) => field.key === key)?.kind ?? (isNumber(value) ? "number" : "text")}
        >
          <dt>{documentLabel(key)}</dt>
          <dd>{isJsonValue(value) ? <SheetValue value={value} /> : null}</dd>
        </div>
      ))}
    </dl>
  );
}

export function CharacterSheet({ seat, avatar, portrait, markdown }: SheetProps) {
  const sections = new Map<string, SheetSeat["state"][number][]>();

  for (const row of seat.state) {
    const name = seat.state_fields?.find((field) => field.key === row.key)?.group.trim() ?? "";
    const items = sections.get(name || "状态") ?? [];
    items.push(row);
    sections.set(name || "状态", items);
  }

  return (
    <section className="fs-sheet" aria-label={seat.name + "的人物文档"} data-testid="native-sheet">
      {portrait}
      <header data-testid="sheet-head" className="fs-sheet__head">
        {avatar}
        <div>
          <h3>{seat.name}</h3>
          <p>{seatRoleLabels[seat.role]}</p>
        </div>
      </header>
      {[...sections].map(([name, items]) => (
        <div key={name} className="fs-sheet__section">
          <h4>{documentLabel(name)}</h4>
          <SheetFields items={items} fields={seat.state_fields} />
        </div>
      ))}
      {seat.summary ? (
        <div className="fs-sheet__section">
          <h4>简介</h4>
          <p>{seat.summary}</p>
        </div>
      ) : null}
      {seat.body_markdown ? (
        <div className="fs-sheet__section">
          <h4>正文</h4>
          {markdown?.(seat.body_markdown) ?? <p>{seat.body_markdown}</p>}
        </div>
      ) : null}
    </section>
  );
}
