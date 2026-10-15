import { useRef, useState, type ReactNode } from "react";
import { useFieldAria } from "./fieldContext";
import "../styles/controls.css";

export interface FilePickerProps {
  label: string;
  hint?: ReactNode;
  value?: File | null;
  accept?: string;
  disabled?: boolean;
  onChange: (file: File | null) => void;
}

export function FilePicker({ label, hint, value, accept, disabled, onChange }: FilePickerProps) {
  const input = useRef<HTMLInputElement>(null);
  // A button carries the Field description but not aria-invalid, which buttons do not support.
  const describedBy = useFieldAria()["aria-describedby"];
  const [name, setName] = useState("");
  const selectedName = value === undefined ? name : value?.name ?? "";
  return <span className="fs-file-picker">
    <input ref={input} type="file" hidden tabIndex={-1} aria-hidden="true" accept={accept} disabled={disabled} onChange={(event) => {
      const file = event.target.files?.[0];
      if (file) { setName(file.name); onChange(file); }
      event.target.value = "";
    }} />
    <button type="button" className="fs-file-trigger" aria-describedby={describedBy} aria-label={label} disabled={disabled} onClick={() => { input.current?.click(); }}>
      <svg viewBox="0 0 24 24" width="23" height="23" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 16V3m-5 5 5-5 5 5M4 15v6h16v-6" /></svg>
      <span className="fs-file-copy"><strong>{selectedName || label}</strong>{hint ? <small>{hint}</small> : null}</span>
      <span className="fs-file-action">{selectedName ? "更换文件" : "选择文件"}</span>
    </button>
  </span>;
}
