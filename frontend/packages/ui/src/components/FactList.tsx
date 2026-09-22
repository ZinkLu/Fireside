export interface FactItem {
  id: string;
  statement: string;
}

export interface FactListProps {
  facts: FactItem[];
  emptyText?: string;
  actionLabel?: string; // 如"收进世界"；与 onAction 成对出现
  onAction?: (factId: string) => void;
}

/** 设定列表（P6：不叫 fact）。用于"属于世界 / 只属于这次"两栏。 */
export function FactList({ facts, emptyText = "（暂无）", actionLabel, onAction }: FactListProps) {
  return (
    <ul className="facts">
      {facts.length === 0 && <li className="dim">{emptyText}</li>}
      {facts.map((f) => (
        <li key={f.id}>
          {f.statement}
          {actionLabel && onAction && (
            <button className="minor" onClick={() => onAction(f.id)}>
              {actionLabel}
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}
