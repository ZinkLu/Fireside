import type {
  CharacterMeta,
  DocumentDirectoryEntry,
  DocumentTypeSchema,
  EditorDocType,
  Entity,
  PropertySchema,
  RuleDocumentSchema,
  TreeNode,
} from "@fireside/api-client";
import type { JsonValue } from "@fireside/domain";
import type { FileTreeDrop, FileTreeNode } from "@fireside/editor";
import type { IconName } from "@fireside/ui";

export type SeatOption = "none" | "player" | "npc";

const VALID_ICONS: ReadonlySet<string> = new Set<IconName>([
  "home", "world", "book", "module", "quill", "archive", "plus", "minus", "search",
  "arrow", "external", "upload", "download", "settings", "branch", "spark", "chevron",
  "back", "clock", "menu", "close", "check", "check-circle", "leaf", "play", "pause",
  "stop", "voice", "bookmark", "up", "down", "more", "copy", "lock", "alert",
  "alert-circle", "info", "user", "users", "send", "eye", "mail", "link", "palette",
  "refresh", "sliders", "edit", "trash", "moon", "data", "map", "target", "folder",
  "folder-open", "new-folder", "file", "file-new", "pin", "box", "flag", "dice",
]);


export function normKey(raw: string): string {
  return raw.trim().toLocaleLowerCase();
}

export function toIconName(raw: string | undefined, fallback: IconName = "file"): IconName {
  if (raw !== undefined && VALID_ICONS.has(raw)) {
    // SAFETY: VALID_ICONS is built from literal IconName strings only, so membership proves raw is an IconName.
    return raw as IconName;
  }

  return fallback;
}

/** The seat a document's typed metadata gives it; documents without metadata do not sit. */
export function seatOptionOf(meta: CharacterMeta | null | undefined): SeatOption {
  return meta?.seat ?? "none";
}

export function findDocTypeSchema(type: EditorDocType, schema: RuleDocumentSchema): DocumentTypeSchema {
  const clean = normKey(type);
  const found = schema.doc_types.find((item) => normKey(item.key) === clean);

  if (found) return found;

  return schema.doc_types[0];
}

export function docIconFor(doc: DocumentDirectoryEntry, schema: RuleDocumentSchema): IconName {
  return toIconName(findDocTypeSchema(doc.doc_type, schema).icon);
}

// Local guard: node --test imports this module directly, so runtime imports are not allowed.
function isText(value: JsonValue): value is string {
  return typeof value === "string";
}

export function formatAttrValue(value: JsonValue): string {
  return isText(value) ? value : JSON.stringify(value);
}

function defaultFoldersFor(schema: RuleDocumentSchema): { id: string; name: string; type: EditorDocType }[] {
  return schema.doc_types
    .filter((item) => item.default_folder.trim() !== "")
    .map((item) => ({ id: `dir_${item.key}`, name: item.default_folder, type: item.key }));
}

export function reconcileTree(
  saved: readonly TreeNode[],
  docs: readonly DocumentDirectoryEntry[],
  schema: RuleDocumentSchema,
): TreeNode[] {
  const docIds = new Set(docs.map((doc) => doc.id));
  const folders = defaultFoldersFor(schema);

  if (saved.length === 0) {
    const nodes: TreeNode[] = [];
    const byType = new Map<EditorDocType, DocumentDirectoryEntry[]>();

    for (const doc of docs) {
      const list = byType.get(doc.doc_type) ?? [];
      list.push(doc);
      byType.set(doc.doc_type, list);
    }

    const placed = new Set<string>();

    for (const folder of folders) {
      const items = byType.get(folder.type) ?? [];

      if (items.length === 0) continue;
      nodes.push({ id: folder.id, kind: "folder", name: folder.name, parent_id: null });

      for (const doc of items) {
        nodes.push({ id: doc.id, kind: "file", name: "", parent_id: folder.id });
        placed.add(doc.id);
      }
    }

    for (const doc of docs) {
      if (placed.has(doc.id)) continue;
      nodes.push({ id: doc.id, kind: "file", name: "", parent_id: null });
    }

    return nodes;
  }

  const folderIds = new Set(saved.flatMap((node) => node.kind === "folder" ? [node.id] : []));

  const folderByName = new Map(
    saved.flatMap((node): [string, string][] => node.kind === "folder" ? [[normKey(node.name), node.id]] : []),
  );

  const seen = new Set<string>();
  const clean: TreeNode[] = [];

  for (const node of saved) {
    if (seen.has(node.id)) continue;
    const parentId = node.parent_id && folderIds.has(node.parent_id) && node.parent_id !== node.id ? node.parent_id : null;

    if (node.kind === "folder") {
      seen.add(node.id);
      clean.push({ id: node.id, kind: "folder", name: node.name || "新文件夹", parent_id: parentId });
    } else if (docIds.has(node.id)) {
      seen.add(node.id);
      clean.push({ id: node.id, kind: "file", name: "", parent_id: parentId });
    }
  }

  for (const doc of docs) {
    if (seen.has(doc.id)) continue;
    const defaultFolder = folders.find((folder) => folder.type === doc.doc_type);

    const parentId = defaultFolder
      ? (folderIds.has(defaultFolder.id) ? defaultFolder.id : folderByName.get(normKey(defaultFolder.name)) ?? null)
      : null;

    clean.push({ id: doc.id, kind: "file", name: "", parent_id: parentId });
  }

  return clean;
}

export function inferNewDocType(
  tree: readonly TreeNode[],
  docsById: ReadonlyMap<string, DocumentDirectoryEntry>,
  parentId: string | null,
  schema: RuleDocumentSchema,
): EditorDocType {
  const siblingFile = tree.find((node) => node.kind === "file" && (node.parent_id ?? null) === parentId);
  const siblingType = siblingFile ? docsById.get(siblingFile.id)?.doc_type : undefined;

  if (siblingType && schema.doc_types.some(type => type.key === siblingType)) return siblingType;

  if (parentId) {
    const folder = tree.find((node) => node.kind === "folder" && node.id === parentId);

    if (folder) {
      const folderName = normKey(folder.name);

      const matched = schema.doc_types.find((item) =>
        normKey(item.default_folder) === folderName || normKey(item.label) === folderName || normKey(item.key) === folderName,
      );

      if (matched) return matched.key;
    }
  }

  return "text";
}

export function toFileTreeNodes(
  tree: readonly TreeNode[],
  docsById: ReadonlyMap<string, DocumentDirectoryEntry>,
  schema: RuleDocumentSchema,
  dirtyIds?: ReadonlySet<string>,
): FileTreeNode[] {
  return tree.flatMap((node): FileTreeNode[] => {
    if (node.kind === "folder") {
      return [{ id: node.id, name: node.name || "新文件夹", kind: "folder", parentId: node.parent_id ?? null }];
    }

    const doc = docsById.get(node.id);

    if (!doc) return [];

    return [{
      id: doc.id,
      name: doc.name || "未命名",
      kind: "file",
      parentId: node.parent_id ?? null,
      icon: docIconFor(doc, schema),
      badge: dirtyIds?.has(doc.id) ? "•" : undefined,
    }];
  });
}

export function applyTreeMove(tree: readonly TreeNode[], id: string, to: FileTreeDrop): TreeNode[] {
  const target = tree.find((node) => node.id === id);

  if (!target) return [...tree];
  const rest = tree.filter((node) => node.id !== id);
  const moved: TreeNode = { ...target, parent_id: to.parentId };
  const at = to.beforeId ? rest.findIndex((node) => node.id === to.beforeId) : -1;

  if (at >= 0) rest.splice(at, 0, moved);
  else rest.push(moved);

  return rest;
}

export function ancestorsOf(byId: ReadonlyMap<string, TreeNode>, id: string): string[] {
  const ids: string[] = [];
  const guard = new Set<string>([id]);

  for (let current = byId.get(id); current?.parent_id; current = byId.get(current.parent_id)) {
    if (guard.has(current.parent_id)) break;
    guard.add(current.parent_id);
    ids.push(current.parent_id);
  }

  return ids;
}

export function descendantsOf(tree: readonly TreeNode[], id: string): TreeNode[] {
  const result: TreeNode[] = [];

  const walk = (parentId: string) => {
    for (const node of tree) {
      if (node.parent_id === parentId) {
        result.push(node);

        if (node.kind === "folder") walk(node.id);
      }
    }
  };

  walk(id);

  return result;
}

export function folderPathOf(byId: ReadonlyMap<string, TreeNode>, id: string): string {
  const names: string[] = [];

  for (const parentId of ancestorsOf(byId, id)) {
    const folder = byId.get(parentId);

    if (folder?.name) names.unshift(folder.name);
  }

  return names.join(" / ");
}

export function uniqueEntityName(base: string, entities: readonly Pick<Entity, "name" | "aliases">[]): string {
  const taken = new Set(
    entities
      .flatMap((item) => [item.name, ...item.aliases])
      .map((name) => name.trim().toLowerCase()),
  );

  const clean = base.trim() || "未命名";

  if (!taken.has(clean.toLowerCase())) return clean;

  for (let n = 2; n < 1000; n += 1) {
    const candidate = `${clean} ${String(n)}`;

    if (!taken.has(candidate.toLowerCase())) return candidate;
  }

  return `${clean} ${Date.now().toString(36)}`;
}

export function matchesSchemaProp(propKey: string, schemaProp: PropertySchema): boolean {
  const clean = normKey(propKey);

  if (normKey(schemaProp.key) === clean) return true;

  return schemaProp.aliases.some((alias) => normKey(alias) === clean);
}
