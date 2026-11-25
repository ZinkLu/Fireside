import { useRef, useState, type ReactNode } from "react";
import { Icon } from "./Icon";
import { useFieldAria } from "./fieldContext";

export interface FilePickerProps {
  label: string;
  hint?: ReactNode;
  value?: File | null;
  accept?: string;
  disabled?: boolean;
  onChange: (file: File | null) => void;
  /** Several files at once (e.g. a folder of entries); `onChange` still receives the first. */
  multiple?: boolean;
  onFiles?: (files: File[]) => void;
}

export function FilePicker({ label, hint, value, accept, disabled, onChange, multiple = false, onFiles }: FilePickerProps) {
  const input = useRef<HTMLInputElement>(null);
  // A button carries the Field description but not aria-invalid, which buttons do not support.
  const describedBy = useFieldAria()["aria-describedby"];
  const [name, setName] = useState("");
  const selectedName = value === undefined ? name : value?.name ?? "";

  return <span className="fs-file-picker">
    <input ref={input} type="file" hidden tabIndex={-1} aria-hidden="true" accept={accept} multiple={multiple} disabled={disabled} onChange={(event) => {
      const files = Array.from(event.target.files ?? []);
      const file = files.at(0);

      if (file) { setName(files.length > 1 ? `${file.name} 等 ${String(files.length)} 个文件` : file.name); onChange(file); onFiles?.(files); }

      event.target.value = "";
    }} />
    <button type="button" className="fs-file-trigger" aria-describedby={describedBy} aria-label={label} disabled={disabled} onClick={() => { input.current?.click(); }}>
      <Icon name="upload" size={23} />
      <span className="fs-file-copy"><strong>{selectedName || label}</strong>{hint ? <small>{hint}</small> : null}</span>
      <span className="fs-file-action">{selectedName ? "更换文件" : "选择文件"}</span>
    </button>
  </span>;
}
