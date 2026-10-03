import type { InputHTMLAttributes } from "react";
import { NumberInput } from "./NumberInput";

export interface TextInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value"> {
  value: string;
  onChange: (value: string) => void;
}

export function TextInput({ value, onChange, type = "text", ...rest }: TextInputProps) {
  if (type === "number") return <NumberInput {...rest} value={value} onChange={onChange} />;
  return <input type={type} value={value} onChange={(e) => { onChange(e.target.value); }} {...rest} />;
}
