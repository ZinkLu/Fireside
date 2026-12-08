import type { TreeNode } from "@fireside/api-client";
import type { JsonObject, JsonValue } from "@fireside/domain";
import type { AuthoringConflict, AuthoringOperation, AuthoringProposal, AuthoringResolution, ConflictChoice } from "./types";

// JSON discriminators stay local: node --test imports this module directly, and
// directly tested modules keep runtime self-containment (type-only imports only).
const isStringValue = (value: JsonValue): value is string => typeof value === "string";
const isNumberValue = (value: JsonValue): value is number => typeof value === "number";
const isBooleanValue = (value: JsonValue): value is boolean => typeof value === "boolean";
const isJsonObjectValue = (value: JsonValue): value is JsonObject => typeof value === "object" && value !== null && !Array.isArray(value);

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

const FIELD_LABELS = {
  name: "名称", doc_type: "文档类型", aliases: "别名", description: "世界简介", body_markdown: "正文", attributes: "属性",
  summary: "公开简介", title: "标题", seed: "GM 开场构思", file_tree: "文档树",
} satisfies Record<string, string>;

const CONFLICT_REASON_LABELS = {
  body_conflict: "同一段落或正文区域双方均有修改",
  field_conflict: "同一字段双方均有修改",
  body_and_field_conflict: "正文与字段双方均有修改",
  tree_conflict: "目录中同一节点双方均有修改",
  entity_deleted: "目标文档已被删除",
  name_conflict: "目标位置已存在同名文档",
  missing_parent: "目标文件夹已被删除",
  missing_baseline: "文档基准记录不可用（无法自动比对），请核对内容或重新生成",
} satisfies Record<string, string>;

const DOC_TYPE_LABELS = { text: "正文", character: "人物", item: "物件" } satisfies Record<string, string>;

/** Read an own key of a label map; open JSON keys are arbitrary, so the prototype never answers. */
function lookupLabel(labels: Record<string, string>, key: string): string | undefined {
  return Object.hasOwn(labels, key) ? labels[key] : undefined;
}

export function formatAuthoringStatus(status: { message: string; code?: string; args?: Record<string, string> }): string {
  const name = (status.args?.name ?? "").trim();

  switch (status.code) {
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

function printable(value: JsonValue, translated = true): string {
  if (value === null || value === undefined) return "";

  if (isStringValue(value)) return value;

  if (Array.isArray(value)) return value.map(item => printable(item, translated)).join("\n");

  if (isJsonObjectValue(value)) return Object.entries(value).filter(([, entry]) => entry !== null && entry !== undefined).map(([key, entry]) => `${translated ? lookupLabel(FIELD_LABELS, key) ?? key : key}: ${printable(entry, translated)}`).join("\n");

  return isNumberValue(value) || isBooleanValue(value) ? String(value) : "";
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
  return lookupLabel(CONFLICT_REASON_LABELS, reason) ?? "该项与当前内容存在冲突，需手动确认";
}

export interface ConflictFieldView {
  key: string;
  label: string;
  base: string;
  ours: string;
  theirs: string;
}

/** Read one FIELD_LABELS key from a conflict state; the generated type has no index signature. */
function beforeStateField(state: AuthoringConflict["base"], key: string): JsonValue {
  if (state === null || state === undefined) return undefined;

  // SAFETY: conflict states are server JSON per the generated schema, which erases the
  // JsonValue contract to unknown; the cast restores it for a single field read.
  const fields = state as JsonObject;

  return fields[key];
}

/** Read one FIELD_LABELS key from an operation; the generated type has no index signature. */
function operationField(operation: AuthoringOperation, key: string): JsonValue {
  // SAFETY: operations are server JSON per the generated schema, which erases the
  // JsonValue contract to unknown; the cast restores it for a single field read.
  const fields = operation as JsonObject;

  return fields[key];
}

export function conflictFields(conflict: AuthoringConflict, names: Record<string, string> = {}): ConflictFieldView[] {
  const keys = conflict.conflicting_fields.length
    ? conflict.conflicting_fields
    : Object.keys(FIELD_LABELS).filter(
      key => beforeStateField(conflict.base, key) !== undefined
        || beforeStateField(conflict.ours, key) !== undefined
        || beforeStateField(conflict.theirs, key) !== undefined,
    );

  const describe = (key: string, state: AuthoringConflict["base"]): string => {
    if (key === "file_tree") {
      const tree = state?.file_tree;

      return tree ? formatTreeNodes(tree, names) : "";
    }

    const value = beforeStateField(state, key);

    if (value === null || value === undefined) return "";

    if (key === "doc_type" && isStringValue(value)) return lookupLabel(DOC_TYPE_LABELS, value) ?? value;

    return printable(value);
  };

  return keys.map(key => ({
    key,
    label: lookupLabel(FIELD_LABELS, key) ?? key,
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
  attributes?: JsonObject;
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

    if (isStringValue(val)) draft.body_markdown = val;
  }

  if (fields.has("name")) {
    const val = preferred?.name ?? fallback?.name ?? operation.name;

    if (isStringValue(val)) draft.name = val;
  }

  if (fields.has("doc_type")) {
    const val = preferred?.doc_type ?? fallback?.doc_type ?? operation.doc_type;

    if (isStringValue(val)) draft.doc_type = val;
  }

  if (fields.has("summary")) {
    const val = preferred?.summary ?? fallback?.summary ?? operation.summary;

    if (isStringValue(val)) draft.summary = val;
  }

  if (fields.has("description")) {
    const val = preferred?.description ?? fallback?.description ?? operation.description;

    if (isStringValue(val)) draft.description = val;
  }

  if (fields.has("aliases")) {
    const val = preferred?.aliases ?? fallback?.aliases ?? operation.aliases;

    if (Array.isArray(val)) draft.aliases = [...val];
  }

  if (fields.has("attributes")) {
    const val = preferred?.attributes ?? fallback?.attributes ?? operation.attributes;

    if (val instanceof Object) {
      // SAFETY: the generated schema erases the JsonValue attribute values to unknown;
      // the record is server JSON, so the cast restores the domain JsonObject contract.
      draft.attributes = { ...(val as JsonObject) };
    }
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

  // Optional draft fields are added only when present: an omitted key and an
  // explicit undefined mean different things to the apply endpoint.
  const manualFields = ["name", "doc_type", "summary", "description", "aliases", "attributes", "body_markdown", "file_tree"] as const;

  for (const field of manualFields) {
    const value = draft[field];

    if (value !== undefined) Object.assign(base, { [field]: value });
  }

  return base;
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
  return Object.keys(FIELD_LABELS).filter((key) => {
    if (!Object.hasOwn(operation, key)) return false;
    const value = operationField(operation, key);

    return value !== undefined && value !== null;
  }).map((key) => {
    const value = operationField(operation, key);
    const before = beforeStateField(operation.before, key);

    const describe = (item: JsonValue): string => {
      if (key === "doc_type" && isStringValue(item)) return lookupLabel(DOC_TYPE_LABELS, item) ?? item;

      return printable(item);
    };

    return { key, label: lookupLabel(FIELD_LABELS, key) ?? key, before: describe(before), after: describe(value) };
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

    return `${String(index + 1)}. ${operation.action}${name ? ` · ${name}` : ""}\n${operationChanges(operation).map(change => `${change.key}: ${printable(operationField(operation, change.key), false)}`).join("\n")}`;
  }).join("\n\n")}`;
}

export function validSelection(text: string): string {
  const value = text.trim();

  return value.length > 0 && value.length <= 160 ? value : "";
}

export function safeCitationUrl(value: string | null | undefined): string | undefined {
  if (!value) return undefined;

  try {
    const url = new URL(value);

    return url.protocol === "https:" || url.protocol === "http:" ? url.href : undefined;
  } catch { return undefined; }
}
