import { useState } from "react";
import { useFieldAria } from "./fieldContext";
import "../styles/controls.css";

const SWATCHES = ["#ffffff", "#f6f2ea", "#d8c49b", "#648368", "#6589a6", "#ad775c", "#8f647e", "#252b2a"];

export interface ColorInputProps {
  value: string;
  onChange: (value: string) => void;
  "aria-label": string;
  disabled?: boolean;
}

export function ColorInput({ value, onChange, ...props }: ColorInputProps) {
  const [text, setText] = useState(value);
  const [previous, setPrevious] = useState(value);
  if (previous !== value) { setPrevious(value); setText(value); }
  const valid = /^#[\da-f]{6}$/i.test(text);
  const aria = useFieldAria(undefined, !valid);
  const update = (next: string) => { setText(next); if (/^#[\da-f]{6}$/i.test(next)) onChange(next.toLowerCase()); };
  return <span className="fs-color-input">
    <span className="fs-color-entry"><span className="fs-color-preview" style={{ backgroundColor: value }} aria-hidden="true" /><input {...props} type="text" value={text} maxLength={7} spellCheck={false} autoComplete="off" {...aria} title="#RRGGBB" onChange={(event) => { update(event.target.value); }} onBlur={() => { if (!valid) setText(value); }} /></span>
    <span className="fs-color-swatches" role="group" aria-label={`${props["aria-label"]}预设颜色`}>{SWATCHES.map((color) => <button type="button" key={color} className="fs-color-swatch" style={{ backgroundColor: color }} aria-label={`${props["aria-label"]} ${color}`} aria-pressed={value.toLowerCase() === color} disabled={props.disabled} onClick={() => { update(color); }}><span aria-hidden="true" /></button>)}</span>
  </span>;
}
