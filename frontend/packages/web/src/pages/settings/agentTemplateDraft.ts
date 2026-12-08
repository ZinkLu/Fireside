// Agent template drafts: the editable form of a role template and the request body it saves as.
import type { AgentLoopName, AgentTemplate, AgentTemplateInput, HarnessSettingsInput } from "@fireside/api-client";

export type HarnessNumKey =
  | "spill_over_chars"
  | "spill_preview_chars"
  | "compact_target_fraction"
  | "compact_trigger_tokens"
  | "compact_keep_tool_pairs"
  | "compact_keep_messages";

export interface HarnessNumSpec {
  key: HarnessNumKey;
  label: string;
  hint: string;
  /** Error text when it differs from asking for the hint. */
  invalid?: string;
  step?: string;
  on: "spill" | "compact";
  /** An optional setting may stay empty, which clears it. */
  optional?: boolean;
  ok: (n: number) => boolean;
}

export const HARNESS_NUMS: readonly HarnessNumSpec[] = [
  { key: "spill_over_chars", label: "工具结果单独保存的字符阈值", hint: "500–200000 个字符", on: "spill", ok: (n) => Number.isInteger(n) && n >= 500 && n <= 200000 },
  { key: "spill_preview_chars", label: "工具结果预览长度", hint: "100–20000 个字符", on: "spill", ok: (n) => Number.isInteger(n) && n >= 100 && n <= 20000 },
  { key: "compact_target_fraction", label: "压缩后的上下文占比", hint: "大于 0.1、小于 1，例如 0.5 表示一半。", step: "0.05", on: "compact", ok: (n) => n > 0.1 && n < 1 },
  {
    key: "compact_trigger_tokens",
    label: "触发压缩的词元数",
    hint: "可选，1000–10000000 词元；与上下文占比先到者为准，留空则只看占比。",
    invalid: "请填写 1000–10000000 词元，或留空。",
    on: "compact",
    optional: true,
    ok: (n) => Number.isInteger(n) && n >= 1000 && n <= 10000000,
  },
  { key: "compact_keep_tool_pairs", label: "保留最近的工具调用组数", hint: "0–50 组", on: "compact", ok: (n) => Number.isInteger(n) && n >= 0 && n <= 50 },
  { key: "compact_keep_messages", label: "摘要时保留原文的最近消息数", hint: "2–100 条", on: "compact", ok: (n) => Number.isInteger(n) && n >= 2 && n <= 100 },
];

export interface TemplateDraft {
  loop: AgentLoopName | "";
  model: string;
  systemPrompt: string;
  spill: boolean;
  compact: boolean;
  nums: Record<HarnessNumKey, string>;
}

// SAFETY: Object.fromEntries is fed exactly the HARNESS_NUMS keys with string values, so the record covers every HarnessNumKey.
export const templateDraft = (t: AgentTemplate): TemplateDraft => ({
  loop: t.loop ?? "",
  model: t.model ?? "",
  systemPrompt: t.system_prompt,
  spill: t.harness.spill,
  compact: t.harness.compact,
  nums: Object.fromEntries(HARNESS_NUMS.map(({ key }) => [key, String(t.harness[key] ?? "")])) as Record<HarnessNumKey, string>,
});

export function numError(d: TemplateDraft, spec: HarnessNumSpec): string | undefined {
  const raw = d.nums[spec.key].trim();

  if (!raw && spec.optional) return undefined;

  return raw && spec.ok(Number(raw)) ? undefined : (spec.invalid ?? `请填写 ${spec.hint}。`);
}

export const templateValid = (d: TemplateDraft) => HARNESS_NUMS.every((spec) => !numError(d, spec));

/** Empty input is sent as null, which clears an optional setting; validation keeps required ones filled. */
const harnessNumber = (raw: string): number | null => (raw.trim() ? Number(raw) : null);

// SAFETY: Object.fromEntries is fed exactly the HARNESS_NUMS keys with number-or-null values, matching Pick<HarnessSettingsInput, HarnessNumKey>.
export const templateBody = (d: TemplateDraft): AgentTemplateInput => ({
  loop: d.loop,
  model: d.model.trim(),
  system_prompt: d.systemPrompt,
  harness: {
    spill: d.spill,
    compact: d.compact,
    ...Object.fromEntries(HARNESS_NUMS.map(({ key }) => [key, harnessNumber(d.nums[key])])) as Pick<HarnessSettingsInput, HarnessNumKey>,
  },
});
