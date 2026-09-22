export interface TextInputProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
  autoFocus?: boolean;
  onEnter?: () => void;
  onEscape?: () => void;
}

/** 文本输入。裸 <input> 只允许出现在 ui 包内部（见本包 README）。 */
export function TextInput({
  value,
  onChange,
  placeholder,
  className = "",
  autoFocus = false,
  onEnter,
  onEscape,
}: TextInputProps) {
  return (
    <input
      className={`ty-input ${className}`}
      value={value}
      placeholder={placeholder}
      autoFocus={autoFocus}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") onEnter?.();
        if (e.key === "Escape") onEscape?.();
      }}
    />
  );
}
