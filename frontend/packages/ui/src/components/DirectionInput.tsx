import type { ReactNode } from "react";

import { TextArea } from "./TextArea";

export interface DirectionInputProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  busy: boolean; // 推演中
  blocked: boolean; // 有未处理的草稿
  placeholder?: string;
  submitLabel?: string;
  children?: ReactNode; // 选项区（旁白开关、导演提示……）
}

const DEFAULT_PLACEHOLDER =
  "下一幕的方向：给意图，不给台词；指定要到达哪里，不指定怎么到达。例：这一幕结束时，秦捕头必须意识到柳先生在查当年的案子。";

/** 驱动席输入（PRD §8.2 / §17.2）：引导给意图而非台词，这是产品最难的引导之一。 */
export function DirectionInput({
  value,
  onChange,
  onSubmit,
  busy,
  blocked,
  placeholder = DEFAULT_PLACEHOLDER,
  submitLabel = "推这一幕",
  children,
}: DirectionInputProps) {
  const disabled = busy || blocked;
  return (
    <div className="direction-box">
      <div className="direction-row">
        <TextArea
          className="direction-text"
          placeholder={placeholder}
          value={value}
          onChange={onChange}
          disabled={disabled}
          onSubmit={() => !disabled && value.trim() && onSubmit()}
        />
        <button onClick={onSubmit} disabled={disabled || !value.trim()}>
          {busy ? "推演中……" : blocked ? "先处理上面的草稿" : submitLabel}
        </button>
      </div>
      {children && !disabled && <div className="direction-options">{children}</div>}
    </div>
  );
}
