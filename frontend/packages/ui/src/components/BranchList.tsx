export interface BranchItem {
  id: string;
  name: string;
}

export interface BranchListProps {
  branches: BranchItem[];
  activeId: string;
  canonId: string | null;
  onSelect: (branchId: string) => void;
  onSetCanon?: (branchId: string) => void; // 不传 = 只读（角色视图）
}

/** 平行线列表（P6：不叫 branch）。正传是指针，可切换。 */
export function BranchList({ branches, activeId, canonId, onSelect, onSetCanon }: BranchListProps) {
  return (
    <ul className="branches">
      {branches.map((b) => (
        <li key={b.id} className={b.id === activeId ? "active" : ""}>
          <button className="branch-name" onClick={() => onSelect(b.id)}>
            {b.name}
            {b.id === canonId && <em>（正传）</em>}
          </button>
          {b.id !== canonId && onSetCanon && (
            <button className="minor" onClick={() => onSetCanon(b.id)}>
              设为正传
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}
