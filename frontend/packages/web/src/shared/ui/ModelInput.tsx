// glossary-exception: 模型选择框（只用于全局设置与 Agent 档案页）。
import { TextInput } from "@fireside/ui";
import { useId } from "react";
import { useModels } from "../../entities/settings";

/**
 * 模型选择：可从目录里挑，也可手填任意 "anthropic:<名字>" / "openai:<名字>"（不在目录里的价格未知）。
 * 空串的含义由调用方决定（自动 / 跟模板）。
 */
export function ModelInput({ value, onChange, placeholder, "aria-label": ariaLabel }: { value: string; onChange: (v: string) => void; placeholder?: string; "aria-label"?: string }) {
  const listId = useId();
  const models = useModels();
  return (
    <>
      <TextInput value={value} onChange={onChange} placeholder={placeholder} list={listId} aria-label={ariaLabel} size={36} />
      <datalist id={listId}>
        {(models.data ?? []).map((m) => (
          <option key={m.id} value={m.id}>{`${m.id}（${m.provider}）`}</option>
        ))}
      </datalist>
    </>
  );
}
