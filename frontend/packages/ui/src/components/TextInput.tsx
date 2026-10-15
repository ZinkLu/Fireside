import type { InputHTMLAttributes } from "react";
import { useFieldAria } from "./fieldContext";
import { NumberInput } from "./NumberInput";

export interface TextInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value"> {
  value: string;
  onChange: (value: string) => void;
}

export function TextInput({ value, onChange, type = "text", ...rest }: TextInputProps) {
  const aria = useFieldAria(rest["aria-describedby"], rest["aria-invalid"]);
  // NumberInput merges the Field description itself.
  if (type === "number") return <NumberInput {...rest} value={value} onChange={onChange} />;
  return <input type={type} value={value} onChange={(e) => { onChange(e.target.value); }} {...rest} {...aria} />;
}
