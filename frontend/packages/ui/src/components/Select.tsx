export interface SelectOption<V extends string = string> {
  value: V;
  label: string;
  disabled?: boolean;
}
export interface SelectProps<V extends string = string> {
  value: V | "";
  options: SelectOption<V>[];
  onChange: (value: V) => void;
  placeholder?: string;
  disabled?: boolean;
  "aria-label"?: string;
}

export function Select<V extends string>({ value, options, onChange, placeholder, disabled, ...rest }: SelectProps<V>) {
  return (
    <select value={value} disabled={disabled} onChange={(e) => { onChange(e.target.value as V); }} aria-label={rest["aria-label"]}>
      {placeholder !== undefined ? <option value="">{placeholder}</option> : null}
      {options.map((o) => (
        <option key={o.value} value={o.value} disabled={o.disabled}>
          {o.label}
        </option>
      ))}
    </select>
  );
}
