import { Checkbox } from "./Checkbox";

export interface MultiCheckProps<V extends string = string> {
  options: readonly { value: V; label: string }[];
  value: readonly V[];
  onChange: (value: V[]) => void;
  disabled?: boolean;
}

/** Use group when nested in Field so its label does not toggle the first option. */
export function MultiCheck<V extends string = string>({ options, value, onChange, disabled = false }: MultiCheckProps<V>) {
  return (
    <span className="fs-multicheck">
      {options.map((o) => (
        <Checkbox
          key={o.value}
          checked={value.includes(o.value)}
          disabled={disabled}
          label={o.label}
          onChange={(checked) => {
            onChange(checked ? [...value, o.value] : value.filter((v) => v !== o.value));
          }}
        />
      ))}
    </span>
  );
}
