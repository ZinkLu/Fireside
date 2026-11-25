import type { ReactNode } from "react";

export interface Column<T> {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
}

export interface TableProps<T> {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  empty?: ReactNode;
}

export function Table<T>({ columns, rows, rowKey, empty }: TableProps<T>) {
  if (rows.length === 0 && empty) return <p>{empty}</p>;

  return (
    <div className="fs-table-wrap"><table>
      <thead>
        <tr>
          {columns.map((c) => (
            <th key={c.key} scope="col">{c.header}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={rowKey(r)}>
            {columns.map((c) => (
              <td key={c.key}>{c.render(r)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table></div>
  );
}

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
