export interface TextAreaProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
  rows?: number;
  disabled?: boolean;
  autoFocus?: boolean;
  /** Ctrl / ⌘ + Enter 提交 */
  onSubmit?: () => void;
}

/** 多行输入。裸 <textarea> 只允许出现在 ui 包内部（见本包 README）。 */
export function TextArea({
  value,
  onChange,
  placeholder,
  className = "",
  rows = 3,
  disabled = false,
  autoFocus = false,
  onSubmit,
}: TextAreaProps) {
  return (
    <textarea
      className={`ty-input ty-textarea ${className}`}
      value={value}
      rows={rows}
      placeholder={placeholder}
      disabled={disabled}
      autoFocus={autoFocus}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) onSubmit?.();
      }}
    />
  );
}
