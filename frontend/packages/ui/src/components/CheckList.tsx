export interface CheckOption {
  value: string;
  label: string;
}

export interface CheckListProps {
  options: CheckOption[];
  values: string[];
  onChange: (values: string[]) => void;
}

/** 多选（私下场景的成员、剧本的入席角色）。 */
export function CheckList({ options, values, onChange }: CheckListProps) {
  const toggle = (value: string) =>
    onChange(values.includes(value) ? values.filter((v) => v !== value) : [...values, value]);
  return (
    <div className="ty-checklist">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="checkbox"
          aria-checked={values.includes(o.value)}
          className={`ty-chip ${values.includes(o.value) ? "on" : ""}`}
          onClick={() => toggle(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
