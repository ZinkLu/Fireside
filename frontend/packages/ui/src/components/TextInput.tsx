import type { InputHTMLAttributes } from "react";

export interface TextInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value"> {
  value: string;
  onChange: (value: string) => void;
}

export function TextInput({ value, onChange, type = "text", ...rest }: TextInputProps) {
  return <input type={type} value={value} onChange={(e) => { onChange(e.target.value); }} {...rest} />;
}
