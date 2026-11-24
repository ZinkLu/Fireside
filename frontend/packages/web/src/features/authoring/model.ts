import type { AuthoringOperation, AuthoringProposal } from "./types";

export const authoringStarters = {
  ask: [
    { label: "梳理人物关系", content: "Summarize the main characters and their relationships in the current project. Cite the source documents." },
    { label: "检查设定问题", content: "Read the current project documents. Identify inconsistencies in the setting or character motivations, and cite specific evidence." },
  ],
  edit: [
    { label: "起草一个人物", content: "Draft a character who fits the current setting. Include a summary, motivations and speaking style, and submit a proposal for review." },
    { label: "补充设定", content: "Read the current project documents, identify one setting detail worth expanding, and submit a proposal for review." },
  ],
} as const;

const FIELD_LABELS: Record<string, string> = {
  name: "名称", doc_type: "文档类型", aliases: "别名", description: "世界简介", body_markdown: "正文", attributes: "属性",
  summary: "公开简介", title: "标题", seed: "模组简介", file_tree: "文档树",
};

export const operationLabels: Record<AuthoringOperation["action"], string> = {
  replace_tree: "调整文档树", create_entity: "新建文档", update_entity: "修改文档", update_world: "修改世界介绍", update_module: "修改模组",
};
function printable(value: unknown, translated = true): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(item => printable(item, translated)).join("\n");
  if (typeof value === "object") return Object.entries(value).filter(([, entry]) => entry !== null && entry !== undefined).map(([key, entry]) => `${translated ? FIELD_LABELS[key] ?? key : key}: ${printable(entry, translated)}`).join("\n");
  return typeof value === "number" || typeof value === "boolean" || typeof value === "bigint" ? String(value) : "";
}
export function operationChanges(operation: AuthoringOperation) {
  return Object.keys(FIELD_LABELS).filter((key) => Object.hasOwn(operation, key) && operation[key as keyof AuthoringOperation] !== undefined && operation[key as keyof AuthoringOperation] !== null).map((key) => {
    const value = operation[key as keyof AuthoringOperation];
    const before = operation.before?.[key as keyof NonNullable<AuthoringOperation["before"]>] as unknown;
    const describe = (item: unknown) => {
      if (key === "doc_type" && typeof item === "string") {
        const labels: Record<string, string> = { text: "正文", character: "人物", item: "物件" };
        return labels[item] ?? item;
      }
      return printable(item);
    };
    return { key, label: FIELD_LABELS[key], before: describe(before), after: describe(value) };
  }).filter((change) => change.before !== change.after);
}
export function latestProposal(initial: AuthoringProposal, local: AuthoringProposal | null): AuthoringProposal {
  if (!local || initial.revision > local.revision) return initial;
  if (local.revision > initial.revision) return local;
  if (initial.status !== "pending") return initial;
  return local;
}
export function proposalPrompt(proposal: AuthoringProposal, names: Record<string, string> = {}) {
  return `${proposal.summary}\n${proposal.operations.map((operation, index) => {
    const name = operation.name ?? operation.before?.name ?? (operation.entity_id ? names[operation.entity_id] : undefined);
    return `${String(index + 1)}. ${operation.action}${name ? ` · ${name}` : ""}\n${operationChanges(operation).map(change => `${change.key}: ${printable(operation[change.key as keyof AuthoringOperation], false)}`).join("\n")}`;
  }).join("\n\n")}`;
}
export function validSelection(text: string): string {
  const value = text.trim();
  return value.length > 0 && value.length <= 160 ? value : "";
}
export function safeCitationUrl(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  try { const url = new URL(value); return url.protocol === "https:" || url.protocol === "http:" ? url.href : undefined; } catch { return undefined; }
}
