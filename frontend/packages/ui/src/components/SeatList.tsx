import { Select } from "./Select";

export interface SeatItem {
  id: string;
  name: string;
  human: boolean;
  persona: string | null;
}

export interface SeatListProps {
  seats: SeatItem[];
  personas?: Record<string, string>; // TRPG 玩家人格：键 → 描述；不传 = 编剧模式
  onToggleHuman: (seatId: string) => void;
  onPersona?: (seatId: string, persona: string) => void;
  onRemove?: (seatId: string) => void;
  addable?: { id: string; name: string }[];
  onAdd?: (characterId: string) => void;
}

const personaLabel = (desc: string) => desc.split("：")[0];

/** 席位（P3）：谁是人、谁是 Agent；换人要便宜。 */
export function SeatList({ seats, personas, onToggleHuman, onPersona, onRemove, addable, onAdd }: SeatListProps) {
  return (
    <ul className="seats">
      {seats.map((s) => (
        <li key={s.id}>
          <span className="seat-name">{s.name}</span>
          <button
            className={`minor seat-occupant ${s.human ? "human" : ""}`}
            title="人与 Agent 随时可换"
            onClick={() => onToggleHuman(s.id)}
          >
            {s.human ? "人" : "Agent"}
          </button>
          {personas && onPersona && (
            <Select
              className="seat-persona"
              value={s.persona ?? ""}
              options={Object.entries(personas).map(([k, v]) => ({ value: k, label: personaLabel(v) }))}
              onChange={(v) => onPersona(s.id, v)}
            />
          )}
          {onRemove && (
            <button className="minor" onClick={() => onRemove(s.id)} title="离席">
              ×
            </button>
          )}
        </li>
      ))}
      {addable && addable.length > 0 && onAdd && (
        <li>
          <Select
            value=""
            options={[
              { value: "", label: "＋ 入席…", disabled: true },
              ...addable.map((c) => ({ value: c.id, label: c.name })),
            ]}
            onChange={onAdd}
          />
        </li>
      )}
    </ul>
  );
}
