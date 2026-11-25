import { useLayoutEffect, useRef, type TextareaHTMLAttributes } from "react";
import { useFieldAria } from "./fieldContext";

export interface TextAreaProps extends Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "onChange" | "value"> {
  value: string;
  onChange: (value: string) => void;
  /** Grow with content until max-height, then scroll within the field. */
  autoGrow?: boolean;
}

export function TextArea({ value, onChange, rows = 3, className = "", autoGrow = false, style, ...rest }: TextAreaProps) {
  const aria = useFieldAria(rest["aria-describedby"], rest["aria-invalid"]);
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const element = ref.current;

    if (!autoGrow || !element) return;
    element.style.height = "auto";
    element.style.height = `${String(element.scrollHeight + element.offsetHeight - element.clientHeight)}px`;
  }, [autoGrow, value]);

  return <textarea ref={ref} rows={rows} value={value} onChange={(e) => { onChange(e.target.value); }} className={className ? `fs-input ${className}` : "fs-input"} style={autoGrow ? { resize: "none", overflowY: "auto", ...style } : style} {...rest} {...aria} />;
}
