export interface DirectionInputProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  busy: boolean; // 推演中
  blocked: boolean; // 有未处理的草稿
  placeholder?: string;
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
}: DirectionInputProps) {
  const disabled = busy || blocked;
  return (
    <div className="direction-box">
      <textarea
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
      />
      <button onClick={onSubmit} disabled={disabled || !value.trim()}>
        {busy ? "推演中……" : blocked ? "先处理上面的草稿" : "推这一幕"}
      </button>
    </div>
  );
}
