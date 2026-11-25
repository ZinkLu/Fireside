import { attributeShape, attributeShapeLabels, attributeText, parseAttributeNumber, type EditableAttributeShape } from "@fireside/domain";
import { Checkbox, Select, TextInput } from "@fireside/ui";
import { useId, useState } from "react";
import { KeyValueTable, type KeyValueCell } from "../../shared/ui/KeyValueTable";

const NEW_SHAPES = (["text", "number", "boolean"] as const).map((value) => ({ value, label: attributeShapeLabels[value] }));
const NUMBER_HINT = "填写数字，例如 12 或 -3.5";

/** Partial input such as "-" or "1." stays in the field; only a finite number is stored, and leaving restores the stored one. */
function NumberValue({ value, label, disabled, onChange }: { value: number; label: string; disabled: boolean; onChange: (value: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const hintId = useId();
  const invalid = draft !== null && parseAttributeNumber(draft) === null;

  return <>
    <TextInput inputMode="decimal" value={draft ?? String(value)} aria-label={label} disabled={disabled}
      aria-invalid={invalid ? true : undefined} aria-describedby={invalid ? hintId : undefined}
      onChange={(next) => {
        setDraft(next);
        const parsed = parseAttributeNumber(next);

        if (parsed !== null && parsed !== value) onChange(parsed);
      }}
      onBlur={() => { setDraft(null); }} />
    {invalid ? <p id={hintId} className="key-value-problem" role="alert">{NUMBER_HINT}；离开后保留 {String(value)}</p> : null}
  </>;
}

/** Text, numbers and yes/no change in place with their own control; other JSON values are kept exactly as they are. */
function AttributeValue({ value, label, disabled, onChange }: KeyValueCell<unknown>) {
  if (typeof value === "string") return <TextInput value={value} aria-label={label} disabled={disabled} onChange={onChange} />;

  if (typeof value === "number") return <NumberValue value={value} label={label} disabled={disabled} onChange={onChange} />;

  if (typeof value === "boolean") return <Checkbox checked={value} aria-label={label} label={value ? "是" : "否"} disabled={disabled} onChange={onChange} />;

  return <code className="key-value-fixed" title="这个值在这里保持原样，可以改名或移除">{attributeText(value)}</code>;
}

/** Author metadata lives in the open attributes object; values keep their JSON type. */
export function EntryAttributes({ attributes, onChange, disabled }: {
  attributes: Record<string, unknown>;
  onChange: ((attributes: Record<string, unknown>) => void) | null;
  disabled: boolean;
}) {
  const [shape, setShape] = useState<EditableAttributeShape>("text");
  const [text, setText] = useState("");
  const [checked, setChecked] = useState(false);
  const number = parseAttributeNumber(text);

  const value = shape === "text" ? { ready: true as const, value: text }
    : shape === "boolean" ? { ready: true as const, value: checked }
      : number === null ? { ready: false as const, problem: text.trim() ? NUMBER_HINT : null } : { ready: true as const, value: number };

  return <KeyValueTable<unknown> label="属性" noun="属性" record={attributes} onChange={onChange} disabled={disabled}
    kind={{ header: "类型", of: (current) => attributeShapeLabels[attributeShape(current)] }}
    renderValue={(cell) => <AttributeValue {...cell} />}
    displayValue={attributeText}
    namePlaceholder="名称，如 阵营"
    addition={{
      kind: <Select<EditableAttributeShape> aria-label="新属性的类型" value={shape} options={NEW_SHAPES} disabled={disabled} onChange={setShape} />,
      render: (control) => shape === "boolean"
        ? <Checkbox checked={checked} aria-label={control.label} label={checked ? "是" : "否"} disabled={control.disabled} onChange={setChecked} />
        : <TextInput value={text} aria-label={control.label} disabled={control.disabled} placeholder={shape === "number" ? "数字" : "值"}
          inputMode={shape === "number" ? "decimal" : undefined} aria-invalid={!value.ready && value.problem ? true : undefined}
          onChange={setText} onKeyDown={control.onKeyDown} />,
      value,
      reset: () => { setText(""); setChecked(false); },
    }} />;
}
