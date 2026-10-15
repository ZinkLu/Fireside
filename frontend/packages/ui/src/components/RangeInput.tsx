import type { CSSProperties } from "react";
import { useFieldAria } from "./fieldContext";
import "../styles/controls.css";

export interface RangeInputProps {
  value: number;
  onChange: (value: number) => void;
  min: number;
  max: number;
  step?: number;
  "aria-label": string;
  disabled?: boolean;
  "aria-valuetext"?: string;
}

export function RangeInput({ value, onChange, ...props }: RangeInputProps) {
  const aria = useFieldAria();
  const progress = props.max > props.min ? Math.max(0, Math.min(100, ((value - props.min) / (props.max - props.min)) * 100)) : 0;
  return <span className="fs-range" style={{ "--fs-range-progress": `${String(progress)}%` } as CSSProperties}><input {...props} {...aria} className="fs-range-input" type="range" value={value} onChange={(event) => { onChange(event.target.valueAsNumber); }} /></span>;
}
