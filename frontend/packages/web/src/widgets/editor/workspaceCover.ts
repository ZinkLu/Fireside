// Workspace cover statistics and rule initial-document selection chain.
// Kept runtime self-contained (type-only imports) so node --test imports it directly.
import type { DocumentDirectoryEntry, RuleDocumentSchema, TreeNode } from "@fireside/api-client";

export type RuleInitialSource = "link" | "last_read" | "default" | "first_readable";

export interface RuleInitialResolution {
  id: string;
  source: RuleInitialSource;
}

export interface RuleInitialDocumentInput {
  requestedDocId: string | null;
  lastReadDocId: string | null;
  defaultDocumentId: string | null;
  tree: readonly TreeNode[];
  docs: readonly DocumentDirectoryEntry[];
}

export interface DocTypeCount {
  key: string;
  label: string;
  count: number;
}

export interface WorkspaceCoverStats {
  documentCount: number;
  folderCount: number;
  referenceCount: number;
  schemaTypeCount: number;
  castCount: number;
  typeBreakdown: DocTypeCount[];
}

export interface RuleDefaultDocumentSource {
  system: string;
  world_id: string;
  active_snapshot_id?: string | null;
  /** Reserved for #22 ④ once backend Rule responses expose `default_document_id`. */
  default_document_id?: string | null;
}

/**
 * Reserved adapter for backend `default_document_id` (#22 ④).
 * TODO(#22 ④): Once GET /api/v1/rules/{system} exposes `default_document_id` in generated
 * API types, drop `RuleDefaultDocumentSource` and read `rule.default_document_id` directly.
 * Until backend lands it, this returns `null` and `resolveRuleInitialDocument` degrades cleanly
 * to the first readable document.
 */
export function resolveRuleDefaultDocumentId(rule: RuleDefaultDocumentSource | null | undefined): string | null {
  const id = rule?.default_document_id?.trim() ?? "";

  return id.length > 0 ? id : null;
}

/** Scope a rule's last-read document key to its active rule version when present. */
export function ruleVersionPositionKey(containerId: string, activeSnapshotId?: string | null): string {
  const version = activeSnapshotId?.trim();

  return version ? `${containerId}@${version}` : containerId;
}

/** Return the first readable document in visual tree order (DFS from root), falling back to docs[0]. */
export function firstReadableDocument(
  tree: readonly TreeNode[],
  docs: readonly DocumentDirectoryEntry[],
): DocumentDirectoryEntry | null {
  if (!docs.length) return null;
  const byId = new Map(docs.map((doc) => [doc.id, doc] as const));
  const children = new Map<string | null, TreeNode[]>();

  for (const node of tree) {
    const parent = node.parent_id ?? null;
    const list = children.get(parent);

    if (list) list.push(node);
    else children.set(parent, [node]);
  }

  const visited = new Set<string>();

  const walk = (parentId: string | null): DocumentDirectoryEntry | null => {
    const list = children.get(parentId);

    if (!list) return null;

    for (const node of list) {
      if (visited.has(node.id)) continue;
      visited.add(node.id);

      if (node.kind === "file") {
        const doc = byId.get(node.id);

        if (doc) return doc;
      } else {
        const nested = walk(node.id);

        if (nested) return nested;
      }
    }

    return null;
  };

  return walk(null) ?? docs[0];
}

/**
 * Resolve which document to open for a rule workspace:
 *   1. Linked readable document (`requestedDocId`)
 *   2. Last-read readable document for this rule version (`lastReadDocId`)
 *   3. Default overview document (`defaultDocumentId`, reserved for #22 ④)
 *   4. First readable document in the rule tree
 *   5. `null` when the directory is empty (shows the workspace cover)
 */
export function resolveRuleInitialDocument({
  requestedDocId,
  lastReadDocId,
  defaultDocumentId,
  tree,
  docs,
}: RuleInitialDocumentInput): RuleInitialResolution | null {
  if (!docs.length) return null;
  const readableIds = new Set(docs.map((doc) => doc.id));

  if (requestedDocId && readableIds.has(requestedDocId)) {
    return { id: requestedDocId, source: "link" };
  }

  if (lastReadDocId && readableIds.has(lastReadDocId)) {
    return { id: lastReadDocId, source: "last_read" };
  }

  if (defaultDocumentId && readableIds.has(defaultDocumentId)) {
    return { id: defaultDocumentId, source: "default" };
  }

  const first = firstReadableDocument(tree, docs);

  return first ? { id: first.id, source: "first_readable" } : null;
}

/** Compute cover statistics purely from already-loaded directory, tree, and schema metadata. */
export function computeWorkspaceCoverStats(
  docs: readonly DocumentDirectoryEntry[],
  tree: readonly TreeNode[],
  schema: RuleDocumentSchema,
): WorkspaceCoverStats {
  const folderCount = tree.reduce((sum, node) => sum + (node.kind === "folder" ? 1 : 0), 0);
  const referenceCount = docs.reduce((sum, doc) => sum + (doc.source ? 1 : 0), 0);
  const labelsByKey = new Map(schema.doc_types.map((item) => [item.key.trim().toLocaleLowerCase(), item.label] as const));
  const counts = new Map<string, DocTypeCount>();

  for (const doc of docs) {
    const key = doc.doc_type.trim().toLocaleLowerCase() || "text";
    const existing = counts.get(key);

    if (existing) {
      existing.count += 1;
    } else {
      counts.set(key, { key, label: labelsByKey.get(key) ?? doc.doc_type, count: 1 });
    }
  }

  const typeBreakdown = [...counts.values()].sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, "zh-CN"));

  return {
    documentCount: docs.length,
    folderCount,
    referenceCount,
    schemaTypeCount: schema.doc_types.length,
    castCount: docs.reduce((sum, doc) => sum + (doc.meta?.seat ? 1 : 0), 0),
    typeBreakdown,
  };
}
