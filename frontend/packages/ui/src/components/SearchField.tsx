import { Icon } from "./Icon";
import { TextInput } from "./TextInput";

export interface SearchFieldProps {
  value: string;
  onChange: (value: string) => void;
  label: string;
  placeholder?: string;
  className?: string;
}

/** Underlined page search with a search icon. */
export function SearchField({ value, onChange, label, placeholder, className }: SearchFieldProps) {
  return (
    <label className={className ? `fs-search-row ${className}` : "fs-search-row"}>
      <Icon name="search" size={16} />
      <TextInput type="search" value={value} onChange={onChange} placeholder={placeholder} aria-label={label} />
    </label>
  );
}
