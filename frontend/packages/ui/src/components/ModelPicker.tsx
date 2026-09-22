import { Select } from "./Select";
import { TextInput } from "./TextInput";

export const CUSTOM_MODEL = "__custom__";

export interface ModelOption {
  id: string;
  label: string;
  configured: boolean; // 对应 API key 是否已配置
  keyEnv: string;
}

export interface ModelPickerProps {
  models: ModelOption[];
  value: string; // 选中的模型 id，或 CUSTOM_MODEL
  customValue: string;
  onChange: (value: string) => void;
  onCustomChange: (value: string) => void;
}

/** 模型选择：目录 + 自定义标识。成本落在用户自己的 key 上，所以必须可选可自填（PRD §13.3）。 */
export function ModelPicker({ models, value, customValue, onChange, onCustomChange }: ModelPickerProps) {
  return (
    <div className="model-picker">
      <label>
        模型
        <Select
          value={value}
          onChange={onChange}
          options={[
            ...models.map((m) => ({
              value: m.id,
              label: m.label,
              disabled: !m.configured,
              hint: m.configured ? undefined : `未配置 ${m.keyEnv}`,
            })),
            { value: CUSTOM_MODEL, label: "自定义…" },
          ]}
        />
      </label>
      {value === CUSTOM_MODEL && (
        <TextInput
          className="custom-model"
          placeholder="provider:model，如 openai:gpt-5"
          value={customValue}
          onChange={onCustomChange}
        />
      )}
    </div>
  );
}
