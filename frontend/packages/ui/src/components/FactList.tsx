export interface FactAction {
  label: string;
  onClick: () => void;
}

export interface FactItem {
  id: string;
  statement: string;
  tag?: string; // 如"仅作者可见"
  muted?: boolean; // 已不再成立
  actions?: FactAction[];
}

export interface FactListProps {
  facts: FactItem[];
  emptyText?: string;
}

/** 设定列表（P6：不叫 fact）。用于"属于世界 / 只属于这条线 / 别的平行线上 / 已不再成立"各栏。 */
export function FactList({ facts, emptyText = "（暂无）" }: FactListProps) {
  return (
    <ul className="facts">
      {facts.length === 0 && <li className="dim">{emptyText}</li>}
      {facts.map((f) => (
        <li key={f.id} className={f.muted ? "muted" : ""}>
          <span className="fact-text">
            {f.statement}
            {f.tag && <span className="fact-tag">{f.tag}</span>}
          </span>
          {f.actions && f.actions.length > 0 && (
            <span className="fact-actions">
              {f.actions.map((a) => (
                <button key={a.label} className="minor" onClick={a.onClick}>
                  {a.label}
                </button>
              ))}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}
