import { keyNameProblem, renameKey, withKeyValue, withoutKey } from "@fireside/domain";
import { Button, TextInput } from "@fireside/ui";
import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import keyValueTableStyles from "./key-value-table.module.css";

/** The value control of an existing row. */
export interface KeyValueCell<V> {
  name: string;
  value: V;
  /** Accessible name of the value control. */
  label: string;
  disabled: boolean;
  onChange: (value: V) => void;
}

/** The value controls of the row that adds a key; their state belongs to the caller. */
export interface KeyValueAddition<V> {
  /** `onKeyDown` adds the row on Enter. */
  render: (control: { label: string; disabled: boolean; onKeyDown: (event: KeyboardEvent<HTMLInputElement>) => void }) => ReactNode;
  /** Shown in the type column of the new row. */
  kind?: ReactNode;
  value: { ready: true; value: V } | { ready: false; problem: string | null };
  reset: () => void;
}

export interface KeyValueTableProps<V> {
  /** Accessible name of the table. */
  label: string;
  /** Localized name for a property row. */
  noun: string;
  record: Readonly<Record<string, V>>;
  /** Null shows the record read-only. */
  onChange: ((record: Record<string, V>) => void) | null;
  disabled?: boolean;
  /** A type column, for records whose values are not all text. */
  kind?: { header: string; of: (value: V) => string };
  renderValue: (cell: KeyValueCell<V>) => ReactNode;
  displayValue: (value: V) => ReactNode;
  addition: KeyValueAddition<V>;
  namePlaceholder: string;
  empty?: string;
}

const pressedEnter = (event: KeyboardEvent<HTMLInputElement>) => event.key === "Enter" && !event.nativeEvent.isComposing;

/** A name is edited as a local draft: Enter or leaving the field renames, Escape restores. Nothing is stored until then. */
export function KeyName({ name, label, validate, disabled, onRename }: {
  name: string;
  label: string;
  validate: (name: string) => string | null;
  disabled: boolean;
  onRename: (from: string, to: string) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const problemId = useId();
  const problem = draft === null ? null : validate(draft);

  const finish = () => {
    // An empty or taken name is dropped: the row keeps its name and value.
    if (draft !== null && !problem && draft.trim() !== name) onRename(name, draft);
    setDraft(null);
  };

  return <>
    <TextInput value={draft ?? name} aria-label={label} disabled={disabled}
      aria-invalid={problem ? true : undefined} aria-describedby={problem ? problemId : undefined}
      onChange={setDraft} onBlur={finish}
      onKeyDown={(event) => {
        if (event.nativeEvent.isComposing) return;

        if (event.key === "Enter") {
          event.preventDefault();

          if (!problem) finish();
        }
        else if (event.key === "Escape" && draft !== null) { event.preventDefault(); setDraft(null); }
      }} />
    {problem ? <p id={problemId} className="key-value-problem" role="alert">{problem}</p> : null}
  </>;
}

/**
 * Author-named keys and their values as one table: values change in place, names are renamed in place,
 * rows are removed, and the last row adds a key. Read-only without `onChange`.
 */
export function KeyValueTable<V>({ label, noun, record, onChange, disabled = false, kind, renderValue, displayValue, addition, namePlaceholder, empty = "未设置" }: KeyValueTableProps<V>) {
  const table = useRef<HTMLTableElement>(null);
  const [newName, setNewName] = useState("");
  // A renamed row keeps its React identity, so focus and the controls in it survive the rename.
  const [carried, setCarried] = useState<ReadonlyMap<string, string>>(() => new Map());
  // Row to focus once a removal has rendered: the next one, else the new name.
  const focusRow = useRef<number | null>(null);
  const problemId = useId();
  const newNameId = useId();
  useLayoutEffect(() => {
    const index = focusRow.current;

    if (index === null) return;
    focusRow.current = null;
    const rows = table.current?.querySelectorAll<HTMLElement>("tbody > tr");
    const row = rows?.length ? rows.item(Math.min(index, rows.length - 1)).querySelector<HTMLElement>("input") : null;
    (row ?? document.getElementById(newNameId))?.focus();
  }, [record, newNameId]);

  const seen = new Set<string>();

  const rows = Object.entries(record).map(([name, value], index) => {
    let key = carried.get(name) ?? `=${name}`;

    // Only an outside change that reuses a renamed row's old name can repeat a key; fall back to the position.
    if (seen.has(key)) key = `${key}#${String(index)}`;
    seen.add(key);

    return { name, value, key };
  });

  const carry = (update: (map: Map<string, string>) => void) => {
    setCarried((previous) => {
      const next = new Map(previous);
      update(next);

      return next;
    });
  };

  if (!onChange) {
    return rows.length ? <table className={`${keyValueTableStyles["key-value-table"]} is-readonly`} aria-label={label}>
      <thead><tr><th scope="col">名称</th>{kind ? <th scope="col">{kind.header}</th> : null}<th scope="col">值</th></tr></thead>
      <tbody>{rows.map(({ name, value, key }) => <tr key={key}>
        <th scope="row">{name}</th>
        {kind ? <td className={keyValueTableStyles["key-value-kind"]}>{kind.of(value)}</td> : null}
        <td className="key-value-value">{displayValue(value)}</td>
      </tr>)}</tbody>
    </table> : <p className={keyValueTableStyles["key-value-empty"]}>{empty}</p>;
  }

  const rename = (from: string, to: string) => {
    const next = renameKey(record, from, to);

    if (!next) return;
    carry((map) => { map.set(to.trim(), map.get(from) ?? `=${from}`); map.delete(from); });
    onChange(next);
  };

  const remove = (name: string, index: number) => {
    carry((map) => { map.delete(name); });
    focusRow.current = index;
    onChange(withoutKey(record, name));
  };

  const nameProblem = newName.trim() ? keyNameProblem(record, newName, noun) : null;
  const valueProblem = addition.value.ready ? null : addition.value.problem;
  const canAdd = !disabled && Boolean(newName.trim()) && !nameProblem && addition.value.ready;

  const add = () => {
    if (!canAdd || !addition.value.ready) return;
    const name = newName.trim();
    carry((map) => { map.delete(name); });
    onChange(withKeyValue(record, name, addition.value.value));
    setNewName("");
    addition.reset();
    // Ready for the next one.
    document.getElementById(newNameId)?.focus();
  };

  const newValueLabel = `新${noun}的值`;

  return <table ref={table} className={keyValueTableStyles["key-value-table"]} aria-label={label}>
    <colgroup><col className={keyValueTableStyles["key-value-name-column"]} />{kind ? <col className={keyValueTableStyles["key-value-kind-column"]} /> : null}<col /><col className={keyValueTableStyles["key-value-action-column"]} /></colgroup>
    <thead><tr>
      <th scope="col">名称</th>{kind ? <th scope="col">{kind.header}</th> : null}<th scope="col">值</th><th scope="col"><span className="sr-only">操作</span></th>
    </tr></thead>
    <tbody>{rows.map(({ name, value, key }, index) => <tr key={key}>
      <td><KeyName name={name} label={`${noun}名称 ${name}`} validate={draft => keyNameProblem(record, draft, noun, name)} disabled={disabled} onRename={rename} /></td>
      {kind ? <td className={keyValueTableStyles["key-value-kind"]}>{kind.of(value)}</td> : null}
      <td className="key-value-value">{renderValue({ name, value, label: `${noun} ${name}`, disabled, onChange: (next) => { onChange(withKeyValue(record, name, next)); } })}</td>
      <td><Button className={keyValueTableStyles["key-value-remove"]} aria-label={`移除${noun} ${name}`} title={`移除${noun}`} disabled={disabled} onClick={() => { remove(name, index); }}>×</Button></td>
    </tr>)}</tbody>
    <tfoot><tr className={keyValueTableStyles["key-value-new"]}>
      <td data-new-key="">
        <TextInput id={newNameId} value={newName} aria-label={`新${noun}名称`} placeholder={namePlaceholder} disabled={disabled}
          aria-invalid={nameProblem ? true : undefined} aria-describedby={nameProblem ? problemId : undefined}
          onChange={setNewName}
          onKeyDown={(event) => {
            if (!pressedEnter(event)) return;
            event.preventDefault();

            if (newName.trim() && !nameProblem) table.current?.querySelector<HTMLElement>("[data-new-value] input, [data-new-value] button")?.focus();
          }} />
        {nameProblem ? <p id={problemId} className="key-value-problem" role="alert">{nameProblem}</p> : null}
      </td>
      {kind ? <td className={keyValueTableStyles["key-value-kind"]}>{addition.kind}</td> : null}
      <td data-new-value="" className="key-value-value">
        {addition.render({ label: newValueLabel, disabled, onKeyDown: (event) => { if (pressedEnter(event)) { event.preventDefault(); add(); } } })}
        {valueProblem ? <p className="key-value-problem" role="alert">{valueProblem}</p> : null}
      </td>
      <td><Button className={keyValueTableStyles["key-value-add"]} disabled={!canAdd} onClick={add}>添加{noun}</Button></td>
    </tr></tfoot>
  </table>;
}
