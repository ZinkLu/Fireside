import type { InputHTMLAttributes } from "react";
import { useFieldAria } from "./fieldContext";
import { NumberInput } from "./NumberInput";

export interface TextInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value"> {
  value: string;
  onChange: (value: string) => void;
}

export function TextInput({ value, onChange, type = "text", className = "", ...rest }: TextInputProps) {
  const aria = useFieldAria(rest["aria-describedby"], rest["aria-invalid"]);

  // NumberInput merges the Field description itself.
  if (type === "number") return <NumberInput {...rest} value={value} onChange={onChange} className={className} />;

  if (type === "color") {
    return (
      <input
        type="color"
        value={value}
        onChange={(e) => { onChange(e.target.value); }}
        className={className ? `fs-color-swatch-input ${className}` : "fs-color-swatch-input"}
        {...rest}
        {...aria}
      />
    );
  }

  return <input type={type} value={value} onChange={(e) => { onChange(e.target.value); }} className={className ? `fs-input ${className}` : "fs-input"} {...rest} {...aria} />;
}
