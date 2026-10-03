export interface MultiCheckProps {
  options: { value: string; label: string }[];
  value: string[];
  onChange: (value: string[]) => void;
}

/** 多选勾选框组。 */
export function MultiCheck({ options, value, onChange }: MultiCheckProps) {
  return (
    <span className="fs-multicheck">
      {options.map((o) => (
        <label key={o.value}>
          <input
            type="checkbox"
            checked={value.includes(o.value)}
            onChange={(e) => { onChange(e.target.checked ? [...value, o.value] : value.filter((v) => v !== o.value)); }}
          />
          {o.label}{" "}
        </label>
      ))}
    </span>
  );
}
