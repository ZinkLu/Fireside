import { TextInput } from "@fireside/ui";
import { Icon } from "./Icon";

/** Page-level search: an underlined row with a search glyph, named by `label` for assistive technology. */
export function SearchField({ value, onChange, label, placeholder, className }: {
  value: string; onChange: (value: string) => void; label: string; placeholder?: string; className?: string;
}) {
  return <label className={className ? `fs-search-row ${className}` : "fs-search-row"}>
    <Icon name="search" size={16} />
    <TextInput type="search" value={value} onChange={onChange} placeholder={placeholder} aria-label={label} />
  </label>;
}
