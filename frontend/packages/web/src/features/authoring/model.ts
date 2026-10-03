import type { AuthoringOperation, AuthoringProposal } from "./types";

const FIELD_LABELS: Record<string, string> = {
  name: "名称", kind: "类型", summary: "简介", aliases: "别名", profile: "人物设定", statement: "设定正文", description: "世界简介",
  persona: "性格与习惯", voice: "说话方式", motivation: "动机与目标", play_notes: "演法备注", initial_beliefs: "初始认知",
  subject: "关系主体", predicate: "关系", object: "关系对象", knowledge: "知晓范围",
};
const KIND_LABELS: Record<string, string> = { character: "人物", place: "地点", item: "物品", faction: "组织", concept: "概念" };

export const operationLabels: Record<AuthoringOperation["action"], string> = {
  create_entity: "新建词条", update_entity: "修改词条", create_fact: "新增设定", revise_fact: "修订设定", update_world: "修改世界介绍",
};
function printable(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(printable).join("\n");
  if (typeof value === "object") return Object.entries(value).filter(([, entry]) => entry !== null && entry !== undefined).map(([key, entry]) => `${FIELD_LABELS[key] ?? key}：${printable(entry)}`).join("\n");
  return typeof value === "number" || typeof value === "boolean" || typeof value === "bigint" ? String(value) : "";
}
export function operationChanges(operation: AuthoringOperation, names: Record<string, string> = {}) {
  return Object.keys(FIELD_LABELS).filter((key) => Object.hasOwn(operation, key) && operation[key as keyof AuthoringOperation] !== undefined && operation[key as keyof AuthoringOperation] !== null).map((key) => {
    const value = operation[key as keyof AuthoringOperation];
    let before = operation.before?.[key];
    if (key === "profile" && value && typeof value === "object" && before && typeof before === "object") {
      const oldProfile = before;
      before = Object.fromEntries(Object.entries(value).filter(([, entry]) => entry !== null && entry !== undefined).map(([field]) => [field, Object.entries(oldProfile).find(([oldField]) => oldField === field)?.[1]]));
    }
    const describe = (item: unknown) => {
      if (key === "knowledge" && item && typeof item === "object" && "scope" in item) {
        if (item.scope === "common") return "公开设定";
        const known = "known_by" in item && Array.isArray(item.known_by) ? item.known_by.filter((id): id is string => typeof id === "string") : [];
        return known.length ? `指定人物知晓：${known.map((id) => names[id] ?? "已指定人物").join("、")}` : "仅作者知晓";
      }
      if (key === "kind" && typeof item === "string") return KIND_LABELS[item] ?? item;
      if ((key === "subject" || key === "object") && typeof item === "string") return names[item] ?? item;
      if (key === "object" && item && typeof item === "object" && "literal" in item) return printable(item.literal);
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
    const name = operation.name ?? (typeof operation.before?.name === "string" ? operation.before.name : operation.entity_id ? names[operation.entity_id] : undefined);
    return `${String(index + 1)}. ${operationLabels[operation.action]}${name ? ` · ${name}` : ""}\n${operationChanges(operation, names).map((change) => `${change.label}：${change.after}`).join("\n")}`;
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
