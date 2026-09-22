import { useEffect, useState } from "react";

import { TextInput } from "./TextInput";

export interface PromptDialogProps {
  open: boolean;
  title: string;
  defaultValue?: string;
  placeholder?: string;
  confirmLabel?: string;
  onConfirm: (value: string) => void;
  onCancel: () => void;
}

/** 自绘输入对话框。规范：禁用 window.prompt / window.confirm（见本包 README）。 */
export function PromptDialog({
  open,
  title,
  defaultValue = "",
  placeholder,
  confirmLabel = "确定",
  onConfirm,
  onCancel,
}: PromptDialogProps) {
  const [value, setValue] = useState(defaultValue);

  useEffect(() => {
    if (open) setValue(defaultValue);
  }, [open, defaultValue]);

  if (!open) return null;

  const confirm = () => {
    if (value.trim()) onConfirm(value.trim());
  };

  return (
    <div className="ty-dialog-backdrop" onMouseDown={onCancel}>
      <div className="ty-dialog" onMouseDown={(e) => e.stopPropagation()}>
        <h3>{title}</h3>
        <TextInput
          value={value}
          onChange={setValue}
          placeholder={placeholder}
          autoFocus
          onEnter={confirm}
          onEscape={onCancel}
        />
        <footer>
          <button type="button" className="minor" onClick={onCancel}>
            取消
          </button>
          <button type="button" onClick={confirm} disabled={!value.trim()}>
            {confirmLabel}
          </button>
        </footer>
      </div>
    </div>
  );
}
