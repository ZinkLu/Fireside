import type { TextareaHTMLAttributes } from "react";

export interface TextAreaProps extends Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "onChange" | "value"> {
  value: string;
  onChange: (value: string) => void;
}

export function TextArea({ value, onChange, rows = 3, ...rest }: TextAreaProps) {
  return <textarea rows={rows} value={value} onChange={(e) => { onChange(e.target.value); }} {...rest} />;
}
