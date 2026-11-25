import type { TreeNode } from "@fireside/api-client";
import type { AuthoringConflict, AuthoringOperation, AuthoringProposal, AuthoringResolution, ConflictChoice } from "./types";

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

const CONFLICT_REASON_LABELS: Record<string, string> = {
  body_conflict: "同一段落或正文区域双方均有修改",
  field_conflict: "同一字段双方均有修改",
  body_and_field_conflict: "正文与字段双方均有修改",
  tree_conflict: "目录中同一节点双方均有修改",
  entity_deleted: "目标文档已被删除",
  name_conflict: "目标位置已存在同名文档",
  missing_parent: "目标文件夹已被删除",
  missing_baseline: "文档基准记录不可用（无法自动比对），请核对内容或重新生成",
};

const STATUS_CODE_BY_MESSAGE: Record<string, string> = {
  "Reading workspace": "reading_workspace",
  "Searching sources": "searching_sources",
  "Finding documents": "finding_documents",
  "Reading document": "reading_document",
  "Reading proposal": "reading_proposal",
  "Editing document": "editing_document",
  "Creating document": "creating_document",
  "Updating document": "updating_document",
  "Organizing directory": "organizing_directory",
  "Updating workspace": "updating_workspace",
  "Reviewing changes": "reviewing_changes",
  "Discarding changes": "discarding_changes",
  "Generating reply": "generating_reply",
  "Saving reply": "saving_reply",
};

export function formatAuthoringStatus(status: { message: string; code?: string; args?: Record<string, string> }): string {
  const code = status.code ?? STATUS_CODE_BY_MESSAGE[status.message];
  const name = (status.args?.name ?? "").trim();
  switch (code) {
    case "reading_workspace": return "正在读取工作区…";
    case "searching_sources": return "正在检索外部资料…";
    case "finding_documents": return "正在查找文档…";
    case "reading_document": return name ? `正在阅读《${name}》…` : "正在阅读文档…";
    case "reading_proposal": return "正在查阅历史提案…";
    case "editing_document": return name ? `正在修改《${name}》…` : "正在修改文档…";
    case "creating_document": return name ? `正在起草《${name}》…` : "正在起草新文档…";
    case "updating_document": return name ? `正在更新《${name}》属性…` : "正在更新文档属性…";
    case "organizing_directory": return "正在整理目录结构…";
    case "updating_workspace": return "正在更新工作区信息…";
    case "reviewing_changes": return name ? `正在核对《${name}》改动…` : "正在核对改动内容…";
    case "discarding_changes": return name ? `正在撤销《${name}》暂存改动…` : "正在撤销暂存改动…";
    case "generating_reply": return "正在整理回复…";
    case "saving_reply": return "正在保存回复…";
    default: return status.message;
  }
}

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

export function formatTreeNodes(nodes: readonly TreeNode[] | null | undefined, names: Record<string, string> = {}): string {
  if (!nodes?.length) return "（根目录为空）";
  const folders = new Map(nodes.filter(n => n.kind === "folder").map(n => [n.id, n]));
  const pathOf = (parentId: string | null | undefined): string => {
    const parts: string[] = [];
    const seen = new Set<string>();
    let cur = parentId ?? "";
    while (cur && !seen.has(cur)) {
      seen.add(cur);
      const folder = folders.get(cur);
      if (!folder) break;
      parts.unshift(folder.name || folder.id);
      cur = folder.parent_id ?? "";
    }
    return parts.join("/");
  };
  return nodes.map(node => {
    const dir = pathOf(node.parent_id);
    const label = node.kind === "folder" ? `[文件夹] ${node.name || node.id}` : (node.name || names[node.id] || node.id);
    return dir ? `${dir}/${label}` : label;
  }).join("\n");
}

export function conflictReasonLabel(reason: string): string {
  return CONFLICT_REASON_LABELS[reason] ?? "该项与当前内容存在冲突，需手动确认";
}

export interface ConflictFieldView {
  key: string;
  label: string;
  base: string;
  ours: string;
  theirs: string;
}

export function conflictFields(conflict: AuthoringConflict, names: Record<string, string> = {}): ConflictFieldView[] {
  const keys = conflict.conflicting_fields.length
    ? conflict.conflicting_fields
    : Object.keys(FIELD_LABELS).filter(
      key => conflict.base?.[key as keyof typeof conflict.base] !== undefined
        || conflict.ours?.[key as keyof typeof conflict.ours] !== undefined
        || conflict.theirs?.[key as keyof typeof conflict.theirs] !== undefined,
    );
  const describe = (key: string, state: AuthoringConflict["base"]): string => {
    if (!state) return "";
    const value = state[key as keyof typeof state] as unknown;
    if (value === null || value === undefined) return "";
    if (key === "file_tree" && Array.isArray(value)) return formatTreeNodes(value as TreeNode[], names);
    if (key === "doc_type" && typeof value === "string") {
      const labels: Record<string, string> = { text: "正文", character: "人物", item: "物件" };
      return labels[value] ?? value;
    }
    return printable(value);
  };
  return keys.map(key => ({
    key,
    label: FIELD_LABELS[key] ?? key,
    base: describe(key, conflict.base),
    ours: describe(key, conflict.ours),
    theirs: describe(key, conflict.theirs),
  }));
}

export interface ManualConflictDraft {
  name?: string;
  doc_type?: string;
  summary?: string;
  description?: string;
  aliases?: string[];
  attributes?: Record<string, unknown>;
  body_markdown?: string;
  file_tree?: TreeNode[];
}

export function initialManualDraft(operation: AuthoringOperation, source: "theirs" | "ours" = "theirs"): ManualConflictDraft {
  const conflict = operation.conflict;
  const preferred = source === "ours" ? conflict?.ours : conflict?.theirs;
  const fallback = source === "ours" ? conflict?.theirs : conflict?.ours;
  const fields = new Set(conflict?.conflicting_fields ?? []);
  const draft: ManualConflictDraft = {};
  if (fields.has("body_markdown") || operation.body_markdown !== undefined && operation.body_markdown !== null) {
    const val = preferred?.body_markdown ?? fallback?.body_markdown ?? operation.body_markdown;
    if (typeof val === "string") draft.body_markdown = val;
  }
  if (fields.has("name")) {
    const val = preferred?.name ?? fallback?.name ?? operation.name;
    if (typeof val === "string") draft.name = val;
  }
  if (fields.has("doc_type")) {
    const val = preferred?.doc_type ?? fallback?.doc_type ?? operation.doc_type;
    if (typeof val === "string") draft.doc_type = val;
  }
  if (fields.has("summary")) {
    const val = preferred?.summary ?? fallback?.summary ?? operation.summary;
    if (typeof val === "string") draft.summary = val;
  }
  if (fields.has("description")) {
    const val = preferred?.description ?? fallback?.description ?? operation.description;
    if (typeof val === "string") draft.description = val;
  }
  if (fields.has("aliases")) {
    const val = preferred?.aliases ?? fallback?.aliases ?? operation.aliases;
    if (Array.isArray(val)) draft.aliases = [...val];
  }
  if (fields.has("attributes")) {
    const val = preferred?.attributes ?? fallback?.attributes ?? operation.attributes;
    if (val && typeof val === "object") draft.attributes = { ...val };
  }
  if (fields.has("file_tree")) {
    const val = preferred?.file_tree ?? fallback?.file_tree ?? operation.file_tree;
    if (Array.isArray(val)) draft.file_tree = val.map(node => ({ ...node }));
  }
  return draft;
}

export function buildResolutionPayload(
  index: number,
  choice: ConflictChoice,
  conflict: AuthoringConflict,
  draft?: ManualConflictDraft,
): AuthoringResolution {
  const base: AuthoringResolution = {
    operation_index: index,
    choice,
    expected_fingerprint: conflict.current_fingerprint ?? undefined,
  };
  if (choice !== "manual" || !draft) return base;
  return {
    ...base,
    ...(draft.name !== undefined ? { name: draft.name } : {}),
    ...(draft.doc_type !== undefined ? { doc_type: draft.doc_type } : {}),
    ...(draft.summary !== undefined ? { summary: draft.summary } : {}),
    ...(draft.description !== undefined ? { description: draft.description } : {}),
    ...(draft.aliases !== undefined ? { aliases: draft.aliases } : {}),
    ...(draft.attributes !== undefined ? { attributes: draft.attributes } : {}),
    ...(draft.body_markdown !== undefined ? { body_markdown: draft.body_markdown } : {}),
    ...(draft.file_tree !== undefined ? { file_tree: draft.file_tree } : {}),
  };
}

export function hasReviewConflicts(proposal: AuthoringProposal): boolean {
  return proposal.status === "pending" && proposal.operations.some(op => op.merge_status === "needs_review");
}

export function splitPickedOperations(proposal: AuthoringProposal, picked: readonly number[]) {
  const clean: number[] = [];
  const conflicts: number[] = [];
  for (const index of picked) {
    if (proposal.operations[index]?.merge_status === "needs_review") conflicts.push(index);
    else clean.push(index);
  }
  return { clean, conflicts };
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
