// glossary-exception: Global model settings use model terminology.
import { sortModels } from "@fireside/domain";
import { Combobox } from "@fireside/ui";
import { useModels } from "../entities/settings/settings";

/** The catalog suggests values; a custom provider:model id remains a valid input. */
export function ModelInput({ value, onChange, placeholder, "aria-label": ariaLabel }: { value: string; onChange: (v: string) => void; placeholder?: string; "aria-label"?: string }) {
  const models = useModels();

  return <Combobox value={value} onChange={onChange} placeholder={placeholder} aria-label={ariaLabel} options={sortModels(models.data ?? []).map((model) => ({ value: model.id, label: model.id, description: model.info?.name ? `${model.info.name} · ${model.provider}` : model.provider }))} emptyText={models.isPending ? "正在加载模型目录…" : models.isError ? "模型目录暂时不可用，仍可直接输入模型名称。" : "没有匹配的模型，可直接输入模型名称。"} />;
}
