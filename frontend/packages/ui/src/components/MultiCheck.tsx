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
        <Checkbox key={o.value} checked={value.includes(o.value)} label={o.label} onChange={(checked) => { onChange(checked ? [...value, o.value] : value.filter((v) => v !== o.value)); }} />
      ))}
    </span>
  );
}
import { Checkbox } from "./Checkbox";
