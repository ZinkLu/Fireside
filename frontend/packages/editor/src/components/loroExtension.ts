import { Extension } from "@tiptap/core";
import type { Mark, Node as ProseMirrorNode } from "@tiptap/pm/model";
import { Plugin, PluginKey, TextSelection } from "@tiptap/pm/state";
import type { EditorView } from "@tiptap/pm/view";
import type { DocumentNode } from "@fireside/domain/document";
import {
  LoroList,
  LoroMap,
  LoroText,
  type ContainerID,
  type Cursor,
  type LoroDoc,
  type UndoManager,
  type Value,
} from "loro-crdt";

const ROOT_DOC_KEY = "doc";
const LOCAL_ORIGIN = "pm-local";
const ALLOWED_MARKS = new Set(["bold", "italic", "code", "link"]);
const MARK_ORDER: Record<string, number> = { bold: 0, italic: 1, code: 2, link: 3 };
const ALLOWED_HREF = /^(https?:\/\/|wiki:)/i;

type AnyLoroMap = LoroMap;

type AnyLoroList = LoroList;

export interface DocumentCollaboration {
  doc: LoroDoc;
  undoManager: UndoManager;
}

export function configureLoroDoc(doc: LoroDoc): void {
  doc.configTextStyle({
    bold: { expand: "after" },
    italic: { expand: "after" },
    code: { expand: "after" },
    link: { expand: "none" },
  });
}

// ---------------------------------------------------------------------------
// LoroDoc -> DocumentNode / Markdown reader (matches backend fireside_docs)
// ---------------------------------------------------------------------------

interface DocumentMark {
  type: string;
  attrs?: Record<string, unknown>;
}

function isLoroMap(value: unknown): value is AnyLoroMap {
  return value instanceof LoroMap;
}

function isLoroList(value: unknown): value is AnyLoroList {
  return value instanceof LoroList;
}

function sortMarks(marks: DocumentMark[]): DocumentMark[] {
  const byType = new Map<string, DocumentMark>();

  for (const mark of marks) {
    if (ALLOWED_MARKS.has(mark.type)) byType.set(mark.type, mark);
  }

  return [...byType.values()].sort((a, b) => (MARK_ORDER[a.type] ?? 99) - (MARK_ORDER[b.type] ?? 99));
}

function marksEqual(a: readonly DocumentMark[] | undefined, b: readonly DocumentMark[] | undefined): boolean {
  const left = a ?? [];
  const right = b ?? [];

  if (left.length !== right.length) return false;

  for (let i = 0; i < left.length; i++) {
    if (left[i].type !== right[i].type) return false;

    if (JSON.stringify(left[i].attrs ?? null) !== JSON.stringify(right[i].attrs ?? null)) return false;
  }

  return true;
}

function marksFromDeltaAttrs(attrs: Record<string, unknown> | undefined): DocumentMark[] {
  if (!attrs) return [];
  const marks: DocumentMark[] = [];

  for (const [key, val] of Object.entries(attrs)) {
    if (val === null || val === undefined || val === false || !ALLOWED_MARKS.has(key)) continue;

    if (key === "link") {
      const href = typeof val === "string"
        ? val
        : typeof val === "object" && "href" in val && typeof (val as Record<string, unknown>).href === "string"
          ? String((val as Record<string, unknown>).href)
          : null;

      if (href && ALLOWED_HREF.test(href)) marks.push({ type: "link", attrs: { href } });
    } else {
      marks.push({ type: key });
    }
  }

  return sortMarks(marks);
}

function marksFromInlineList(raw: unknown): DocumentMark[] {
  if (!Array.isArray(raw)) return [];
  const marks: DocumentMark[] = [];

  for (const item of raw) {
    if (!item || typeof item !== "object" || !("type" in item)) continue;
    const type = (item as Record<string, unknown>).type;

    if (typeof type !== "string" || !ALLOWED_MARKS.has(type)) continue;

    if (type === "link") {
      const attrs = (item as Record<string, unknown>).attrs;

      const href = attrs && typeof attrs === "object" && "href" in attrs && typeof (attrs as Record<string, unknown>).href === "string"
        ? String((attrs as Record<string, unknown>).href)
        : null;

      if (href && ALLOWED_HREF.test(href)) marks.push({ type: "link", attrs: { href } });
    } else {
      marks.push({ type });
    }
  }

  return sortMarks(marks);
}

function readTextContainer(textContainer: LoroText, stripMarks: boolean): DocumentNode[] {
  const nodes: DocumentNode[] = [];

  for (const delta of textContainer.toDelta()) {
    if (typeof delta.insert !== "string" || !delta.insert.length) continue;
    const marks = stripMarks ? [] : marksFromDeltaAttrs(delta.attributes);
    const prev = nodes.at(-1);

    if (prev && marksEqual(prev.marks, marks)) {
      prev.text = (prev.text ?? "") + delta.insert;
    } else {
      nodes.push({ type: "text", text: delta.insert, ...(marks.length ? { marks } : {}) });
    }
  }

  return nodes;
}

function readLoroMapNode(nodeMap: AnyLoroMap): DocumentNode {
  const rawName = nodeMap.get("nodeName");
  const type = typeof rawName === "string" && rawName ? rawName : "paragraph";

  const attrsContainer = nodeMap.get("attributes");
  let attrs: Record<string, unknown> | undefined;

  if (isLoroMap(attrsContainer)) {
    const raw = attrsContainer.toJSON() as Record<string, unknown>;
    const cleaned = Object.fromEntries(Object.entries(raw).filter(([, value]) => value !== null && value !== undefined));

    if (Object.keys(cleaned).length > 0) attrs = cleaned;
  }

  const marks = type === "wikiReference" ? marksFromInlineList(nodeMap.get("marks")) : [];

  const content: DocumentNode[] = [];
  const children = nodeMap.get("children");

  if (isLoroList(children)) {
    const stripMarks = type === "codeBlock" || type === "wikiReference";

    for (let i = 0; i < children.length; i++) {
      const child: unknown = children.get(i);

      if (child instanceof LoroText) {
        content.push(...readTextContainer(child, stripMarks));
      } else if (isLoroMap(child)) {
        content.push(readLoroMapNode(child));
      }
    }
  }

  if (!content.length && (type === "doc" || type === "blockquote" || type === "listItem" || type === "tableHeader" || type === "tableCell")) {
    content.push({ type: "paragraph" });
  }

  return {
    type,
    ...(attrs ? { attrs } : {}),
    ...(content.length ? { content } : {}),
    ...(marks.length ? { marks } : {}),
  };
}

export function loroToDocumentNode(doc: LoroDoc): DocumentNode {
  const root = doc.getMap(ROOT_DOC_KEY);

  if (typeof root.get("nodeName") !== "string") {
    return { type: "doc", content: [{ type: "paragraph" }] };
  }

  return readLoroMapNode(root);
}

// ---------------------------------------------------------------------------
// DocumentNode / ProseMirror Node -> LoroDoc structural sync
// ---------------------------------------------------------------------------

interface TextSegment {
  text: string;
  marks: DocumentMark[];
}

interface TextSlot {
  kind: "text";
  text: string;
  segments: TextSegment[];
}

interface NodeSlot {
  kind: "node";
  node: DocumentNode;
}

type ChildSlot = TextSlot | NodeSlot;

function normalizeNodeAttrs(type: string, raw: Record<string, unknown> | undefined): Record<string, Value> {
  if (!raw) return type === "heading" ? { level: 1 } : {};
  const cleaned: Record<string, Value> = {};

  for (const [key, value] of Object.entries(raw)) {
    if (value === null || value === undefined) continue;
    cleaned[key] = value as Value;
  }

  if (type === "heading") {
    const level = typeof cleaned.level === "number" && cleaned.level >= 1 && cleaned.level <= 6 ? cleaned.level : 1;

    return { level };
  }

  if (type === "orderedList") {
    return typeof cleaned.start === "number" && cleaned.start !== 1 ? { start: cleaned.start } : {};
  }

  if (type === "codeBlock") {
    return typeof cleaned.language === "string" && cleaned.language ? { language: cleaned.language } : {};
  }

  if (type === "wikiReference") {
    const target = typeof cleaned.target === "string" ? cleaned.target : "";
    const entityId = typeof cleaned.entityId === "string" && cleaned.entityId.trim() ? cleaned.entityId.trim() : "";

    return entityId ? { entityId, target } : { target };
  }

  if (type === "sourceBlock") {
    return { markdown: typeof cleaned.markdown === "string" ? cleaned.markdown : "" };
  }

  if (type === "tableHeader" || type === "tableCell") {
    const out: Record<string, Value> = {};

    if (typeof cleaned.colspan === "number" && cleaned.colspan > 1) out.colspan = cleaned.colspan;

    if (typeof cleaned.rowspan === "number" && cleaned.rowspan > 1) out.rowspan = cleaned.rowspan;

    return out;
  }

  return cleaned;
}

function pmMarkToDocMark(mark: Mark): DocumentMark | null {
  if (!ALLOWED_MARKS.has(mark.type.name)) return null;

  if (mark.type.name === "link") {
    const href = typeof mark.attrs.href === "string" ? mark.attrs.href : "";

    return ALLOWED_HREF.test(href) ? { type: "link", attrs: { href } } : null;
  }

  return { type: mark.type.name };
}

function pmNodeToDocumentNode(node: ProseMirrorNode): DocumentNode {
  if (node.isText) {
    const marks = sortMarks(node.marks.map(pmMarkToDocMark).filter((m): m is DocumentMark => m !== null));

    return { type: "text", text: node.text ?? "", ...(marks.length ? { marks } : {}) };
  }

  const attrs = normalizeNodeAttrs(node.type.name, node.attrs);
  const content: DocumentNode[] = [];
  node.forEach((child) => {
    content.push(pmNodeToDocumentNode(child));
  });

  const marks = node.type.name === "wikiReference"
    ? sortMarks(node.marks.map(pmMarkToDocMark).filter((m): m is DocumentMark => m !== null))
    : [];

  return {
    type: node.type.name,
    ...(Object.keys(attrs).length ? { attrs } : {}),
    ...(content.length ? { content } : {}),
    ...(marks.length ? { marks } : {}),
  };
}

function groupChildSlots(nodes: readonly DocumentNode[] | undefined): ChildSlot[] {
  const slots: ChildSlot[] = [];
  let buf: TextSegment[] = [];

  const flush = () => {
    if (!buf.length) return;
    slots.push({ kind: "text", text: buf.map((seg) => seg.text).join(""), segments: buf });
    buf = [];
  };

  for (const child of nodes ?? []) {
    if (child.type === "text") {
      if (!child.text) continue;
      const marks = sortMarks(child.marks ?? []);
      const prev = buf.at(-1);

      if (prev && marksEqual(prev.marks, marks)) prev.text += child.text;
      else buf.push({ text: child.text, marks });
    } else {
      flush();
      slots.push({ kind: "node", node: child });
    }
  }

  flush();

  return slots;
}

function textSegmentsEqual(a: readonly DocumentNode[], b: readonly TextSegment[]): boolean {
  if (a.length !== b.length) return false;

  for (let i = 0; i < a.length; i++) {
    if ((a[i].text ?? "") !== b[i].text || !marksEqual(a[i].marks, b[i].marks)) return false;
  }

  return true;
}

function applyTextDiff(container: LoroText, current: string, target: string): void {
  if (current === target) return;
  let left = 0;
  const limit = Math.min(current.length, target.length);

  while (left < limit && current[left] === target[left]) left++;
  let oldEnd = current.length;
  let newEnd = target.length;

  while (oldEnd > left && newEnd > left && current[oldEnd - 1] === target[newEnd - 1]) {
    oldEnd--;
    newEnd--;
  }

  if (left < oldEnd) container.delete(left, oldEnd - left);

  if (left < newEnd) container.insert(left, target.slice(left, newEnd));
}

function applyMarkSpans(container: LoroText, segments: readonly TextSegment[]): void {
  let pos = 0;

  for (const seg of segments) {
    const end = pos + seg.text.length;

    if (end > pos) {
      for (const mark of seg.marks) {
        container.mark({ start: pos, end }, mark.type, mark.attrs ?? {});
      }
    }

    pos = end;
  }
}

function syncTextContainer(container: LoroText, slot: TextSlot, stripMarks: boolean): void {
  applyTextDiff(container, container.toString(), slot.text);
  const desired = stripMarks ? slot.segments.map((s) => ({ text: s.text, marks: [] as DocumentMark[] })) : slot.segments;
  const existing = readTextContainer(container, false);

  if (textSegmentsEqual(existing, desired) || !slot.text.length) return;
  const presentKeys = new Set<string>();

  for (const node of existing) {
    for (const mark of node.marks ?? []) presentKeys.add(mark.type);
  }

  for (const key of presentKeys) {
    container.unmark({ start: 0, end: slot.text.length }, key);
  }

  if (!stripMarks) applyMarkSpans(container, desired);
}

function writeNewTextContainer(container: LoroText, slot: TextSlot, stripMarks: boolean): void {
  if (!slot.text.length) return;
  container.insert(0, slot.text);

  if (!stripMarks) applyMarkSpans(container, slot.segments);
}

function ensureMapContainer(parent: AnyLoroMap, key: string): AnyLoroMap {
  const existing = parent.get(key);

  if (isLoroMap(existing)) return existing;

  return parent.setContainer(key, new LoroMap<Record<string, unknown>>());
}

function ensureListContainer(parent: AnyLoroMap, key: string): AnyLoroList {
  const existing = parent.get(key);

  if (isLoroList(existing)) return existing;

  return parent.setContainer(key, new LoroList<unknown>());
}

function syncAttrs(nodeMap: AnyLoroMap, node: DocumentNode): void {
  const target = normalizeNodeAttrs(node.type, node.attrs);
  const attrsMap = ensureMapContainer(nodeMap, "attributes");

  for (const key of attrsMap.keys()) {
    if (typeof key === "string" && !(key in target)) attrsMap.delete(key);
  }

  for (const [key, value] of Object.entries(target)) {
    if (JSON.stringify(attrsMap.get(key)) !== JSON.stringify(value)) {
      attrsMap.set(key, value);
    }
  }
}

function syncInlineMarks(nodeMap: AnyLoroMap, node: DocumentNode): void {
  if (node.type === "wikiReference" && node.marks?.length) {
    const desired = sortMarks(node.marks);

    if (JSON.stringify(nodeMap.get("marks")) !== JSON.stringify(desired)) {
      nodeMap.set("marks", desired as unknown as Value);
    }
  } else if (nodeMap.get("marks") !== undefined) {
    nodeMap.delete("marks");
  }
}

function childMatchesSlot(existing: unknown, slot: ChildSlot): boolean {
  if (slot.kind === "text") return existing instanceof LoroText;

  return isLoroMap(existing) && existing.get("nodeName") === slot.node.type;
}

function childEqualsSlot(existing: unknown, slot: ChildSlot, stripMarks: boolean): boolean {
  if (slot.kind === "text") {
    if (!(existing instanceof LoroText)) return false;
    const desired = stripMarks ? slot.segments.map((s) => ({ text: s.text, marks: [] as DocumentMark[] })) : slot.segments;

    return textSegmentsEqual(readTextContainer(existing, false), desired);
  }

  if (isLoroMap(existing) && existing.get("nodeName") === slot.node.type) {
    return JSON.stringify(readLoroMapNode(existing)) === JSON.stringify(slot.node);
  }

  return false;
}

function syncMapNode(nodeMap: AnyLoroMap, node: DocumentNode): void {
  if (nodeMap.get("nodeName") !== node.type) nodeMap.set("nodeName", node.type);
  syncAttrs(nodeMap, node);
  syncInlineMarks(nodeMap, node);

  const stripMarks = node.type === "codeBlock" || node.type === "wikiReference";
  const slots = groupChildSlots(node.content);
  const children = ensureListContainer(nodeMap, "children");

  const existing: unknown[] = [];

  for (let i = 0; i < children.length; i++) existing.push(children.get(i));

  let prefix = 0;
  const limit = Math.min(existing.length, slots.length);

  while (prefix < limit && childEqualsSlot(existing[prefix], slots[prefix], stripMarks)) prefix++;

  let oldEnd = existing.length;
  let newEnd = slots.length;

  while (oldEnd > prefix && newEnd > prefix && childEqualsSlot(existing[oldEnd - 1], slots[newEnd - 1], stripMarks)) {
    oldEnd--;
    newEnd--;
  }

  let matched = 0;
  const shared = Math.min(oldEnd - prefix, newEnd - prefix);

  while (matched < shared && childMatchesSlot(existing[prefix + matched], slots[prefix + matched])) {
    const slot = slots[prefix + matched];
    const current = existing[prefix + matched];

    if (slot.kind === "text" && current instanceof LoroText) {
      syncTextContainer(current, slot, stripMarks);
    } else if (slot.kind === "node" && isLoroMap(current)) {
      syncMapNode(current, slot.node);
    }

    matched++;
  }

  const delStart = prefix + matched;

  if (oldEnd > delStart) children.delete(delStart, oldEnd - delStart);

  for (let i = delStart; i < newEnd; i++) {
    const slot = slots[i];

    if (slot.kind === "text") {
      const text = children.insertContainer(i, new LoroText());
      writeNewTextContainer(text, slot, stripMarks);
    } else {
      const childMap = children.insertContainer(i, new LoroMap<Record<string, unknown>>());
      syncMapNode(childMap, slot.node);
    }
  }
}

export function syncDocumentNodeToLoro(doc: LoroDoc, node: DocumentNode, origin = LOCAL_ORIGIN): void {
  syncMapNode(doc.getMap(ROOT_DOC_KEY), node);
  doc.commit({ origin });
}

export function syncPmDocToLoro(doc: LoroDoc, pmDoc: ProseMirrorNode): void {
  syncDocumentNodeToLoro(doc, pmNodeToDocumentNode(pmDoc), LOCAL_ORIGIN);
}

// ---------------------------------------------------------------------------
// ProseMirror <-> Loro cursor mapping (keeps caret stable on remote edits)
// ---------------------------------------------------------------------------

interface TextSpanMapping {
  kind: "text";
  containerId: ContainerID;
  container: LoroText;
  pmStart: number;
  pmEnd: number;
}

interface EmptyContainerMapping {
  kind: "list";
  containerId: ContainerID;
  container: AnyLoroList;
  pmPos: number;
}

type PosMapping = TextSpanMapping | EmptyContainerMapping;

function collectMappings(pmNode: ProseMirrorNode, loroMap: AnyLoroMap, contentStart: number, out: PosMapping[]): void {
  const children = loroMap.get("children");

  if (!isLoroList(children)) return;

  if (pmNode.childCount === 0) {
    out.push({ kind: "list", containerId: children.id, container: children, pmPos: contentStart });

    return;
  }

  let loroIndex = 0;
  let pmPos = contentStart;
  let i = 0;

  while (i < pmNode.childCount && loroIndex < children.length) {
    const child = pmNode.child(i);
    const loroChild: unknown = children.get(loroIndex);

    if (child.isText) {
      const runStart = pmPos;

      while (i < pmNode.childCount && pmNode.child(i).isText) {
        pmPos += pmNode.child(i).nodeSize;
        i++;
      }

      if (loroChild instanceof LoroText) {
        out.push({ kind: "text", containerId: loroChild.id, container: loroChild, pmStart: runStart, pmEnd: pmPos });
      }

      loroIndex++;
    } else {
      if (isLoroMap(loroChild)) {
        if (!child.isLeaf) collectMappings(child, loroChild, pmPos + 1, out);
      }

      pmPos += child.nodeSize;
      i++;
      loroIndex++;
    }
  }
}

function pmPosToCursor(doc: LoroDoc, pmDoc: ProseMirrorNode, pos: number): Cursor | null {
  const mappings: PosMapping[] = [];
  collectMappings(pmDoc, doc.getMap(ROOT_DOC_KEY), 0, mappings);

  for (const m of mappings) {
    if (m.kind === "text" && pos >= m.pmStart && pos <= m.pmEnd) {
      return m.container.getCursor(pos - m.pmStart) ?? null;
    }

    if (m.kind === "list" && pos === m.pmPos) {
      return m.container.getCursor(0) ?? null;
    }
  }

  return null;
}

function cursorToPmPos(doc: LoroDoc, pmDoc: ProseMirrorNode, cursor: Cursor | null, fallback: number): number {
  const maxPos = Math.max(0, pmDoc.content.size);

  if (!cursor) return Math.min(fallback, maxPos);
  const resolved = doc.getCursorPos(cursor);

  if (!resolved) return Math.min(fallback, maxPos);
  const targetId = (resolved.update ?? cursor).containerId();
  const mappings: PosMapping[] = [];
  collectMappings(pmDoc, doc.getMap(ROOT_DOC_KEY), 0, mappings);

  for (const m of mappings) {
    if (m.containerId === targetId) {
      if (m.kind === "text") return Math.min(m.pmEnd, m.pmStart + resolved.offset);

      return Math.min(maxPos, m.pmPos);
    }
  }

  return Math.min(fallback, maxPos);
}

// ---------------------------------------------------------------------------
// Tiptap LoroCollaboration extension
// ---------------------------------------------------------------------------

interface LoroPluginMeta {
  fromLoro?: boolean;
}

type EditKind = "insert" | "delete" | "other";

interface LoroPluginState {
  fromLoro: boolean;
  editKind: EditKind;
}

function classifyTransaction(steps: readonly { toJSON(): unknown }[]): EditKind {
  if (!steps.length) return "other";
  let kind: EditKind | null = null;

  for (const step of steps) {
    const raw = step.toJSON() as {
      stepType?: string;
      from?: number;
      to?: number;
      slice?: { openStart?: number; openEnd?: number; content?: { type?: string }[] };
    };

    if (raw.stepType !== "replace") return "other";
    const open = (raw.slice?.openStart ?? 0) > 0 || (raw.slice?.openEnd ?? 0) > 0;

    if (open) return "other";
    const content = raw.slice?.content;

    if (!content?.length) {
      if (kind && kind !== "delete") return "other";
      kind = "delete";
    } else if (content.every((node) => node.type === "text") && raw.from === raw.to) {
      if (kind && kind !== "insert") return "other";
      kind = "insert";
    } else {
      return "other";
    }
  }

  return kind ?? "other";
}

export function diffProseMirrorRange(
  oldDoc: ProseMirrorNode,
  nextDoc: ProseMirrorNode,
): { from: number; oldEnd: number; newEnd: number } | null {
  const diffStart = oldDoc.content.findDiffStart(nextDoc.content);

  if (diffStart === null) return null;
  const diffEnd = oldDoc.content.findDiffEnd(nextDoc.content);
  let oldEnd = diffEnd ? diffEnd.a : oldDoc.content.size;
  let newEnd = diffEnd ? diffEnd.b : nextDoc.content.size;

  if (oldEnd < diffStart) {
    const overlap = diffStart - oldEnd;
    oldEnd += overlap;
    newEnd += overlap;
  }

  if (newEnd < diffStart) {
    const overlap = diffStart - newEnd;
    oldEnd += overlap;
    newEnd += overlap;
  }

  return { from: diffStart, oldEnd, newEnd };
}

const loroPluginKey = new PluginKey<LoroPluginState>("firesideLoroCollaboration");

export const LoroCollaboration = Extension.create<DocumentCollaboration>({
  name: "loroCollaboration",

  addOptions() {
    return {
      doc: undefined as unknown as LoroDoc,
      undoManager: undefined as unknown as UndoManager,
    };
  },

  addKeyboardShortcuts() {
    return {
      "Mod-z": () => {
        if (!this.options.undoManager.canUndo()) return true;
        this.options.undoManager.undo();

        return true;
      },
      "Mod-Shift-z": () => {
        if (!this.options.undoManager.canRedo()) return true;
        this.options.undoManager.redo();

        return true;
      },
      "Mod-y": () => {
        if (!this.options.undoManager.canRedo()) return true;
        this.options.undoManager.redo();

        return true;
      },
    };
  },

  addProseMirrorPlugins() {
    const { doc, undoManager } = this.options;
    let deferredSync = false;
    let applyingFromLoro = false;

    const applyLoroToView = (view: EditorView) => {
      if (view.isDestroyed || applyingFromLoro) return;
      applyingFromLoro = true;

      try {
        const nextJson = loroToDocumentNode(doc);
        const nextDoc = view.state.schema.nodeFromJSON(nextJson);

        if (nextDoc.eq(view.state.doc)) return;

        const { anchor, head } = view.state.selection;
        const anchorCursor = pmPosToCursor(doc, view.state.doc, anchor);
        const headCursor = anchor === head ? anchorCursor : pmPosToCursor(doc, view.state.doc, head);

        const range = diffProseMirrorRange(view.state.doc, nextDoc);

        if (!range) return;

        const tr = view.state.tr
          .replace(range.from, range.oldEnd, nextDoc.slice(range.from, range.newEnd))
          .setMeta(loroPluginKey, { fromLoro: true } satisfies LoroPluginMeta)
          .setMeta("addToHistory", false);

        const mappedAnchor = cursorToPmPos(doc, tr.doc, anchorCursor, anchor);
        const mappedHead = anchor === head ? mappedAnchor : cursorToPmPos(doc, tr.doc, headCursor, head);

        try {
          tr.setSelection(TextSelection.create(tr.doc, mappedAnchor, mappedHead));
        } catch {
          tr.setSelection(TextSelection.near(tr.doc.resolve(Math.min(mappedAnchor, tr.doc.content.size))));
        }

        view.dispatch(tr);
      } finally {
        applyingFromLoro = false;
      }
    };

    let lastEditKind: EditKind = "other";

    return [
      new Plugin<LoroPluginState>({
        key: loroPluginKey,
        state: {
          init: () => ({ fromLoro: false, editKind: "other" }),
          apply: (tr) => {
            const meta = tr.getMeta(loroPluginKey) as LoroPluginMeta | undefined;
            const fromLoro = Boolean(meta?.fromLoro);

            return { fromLoro, editKind: !fromLoro && tr.docChanged ? classifyTransaction(tr.steps) : "other" };
          },
        },
        props: {
          handleDOMEvents: {
            compositionend(view) {
              if (!deferredSync) return false;
              deferredSync = false;
              queueMicrotask(() => {
                if (!view.isDestroyed && !view.composing) applyLoroToView(view);
              });

              return false;
            },
          },
        },
        view(editorView) {
          undoManager.setOnPush(() => {
            const { anchor, head } = editorView.state.selection;
            const anchorCursor = pmPosToCursor(doc, editorView.state.doc, anchor);
            const headCursor = anchor === head ? anchorCursor : pmPosToCursor(doc, editorView.state.doc, head);

            const cursors = anchorCursor && headCursor
              ? [anchorCursor, headCursor]
              : anchorCursor
                ? [anchorCursor]
                : [];

            return { value: null, cursors };
          });
          undoManager.setOnPop((_isUndo, value) => {
            const anchorCursor = value.cursors.at(0) ?? null;
            const headCursor = value.cursors.at(1) ?? anchorCursor;

            if (!anchorCursor || editorView.isDestroyed) return;
            queueMicrotask(() => {
              if (editorView.isDestroyed) return;
              const anchorPos = cursorToPmPos(doc, editorView.state.doc, anchorCursor, editorView.state.selection.anchor);

              const headPos = headCursor === anchorCursor
                ? anchorPos
                : cursorToPmPos(doc, editorView.state.doc, headCursor, editorView.state.selection.head);

              try {
                const tr = editorView.state.tr
                  .setSelection(TextSelection.create(editorView.state.doc, anchorPos, headPos))
                  .setMeta(loroPluginKey, { fromLoro: true } satisfies LoroPluginMeta);

                editorView.dispatch(tr);
              } catch {
                // Keep ProseMirror's clamped selection if the cursor landed outside a textblock.
              }
            });
          });

          const unsubscribe = doc.subscribe((event) => {
            if (event.by === "local" && event.origin === LOCAL_ORIGIN) return;
            lastEditKind = "other";

            if (editorView.composing) {
              deferredSync = true;

              return;
            }

            applyLoroToView(editorView);
          });

          return {
            update(view, prevState) {
              if (applyingFromLoro || prevState.doc.eq(view.state.doc)) return;
              const state = loroPluginKey.getState(view.state);

              if (state?.fromLoro) return;
              const editKind = state?.editKind ?? "other";
              const mergeable = editKind !== "other" && editKind === lastEditKind;
              undoManager.setMergeInterval(mergeable ? 500 : 0);
              syncPmDocToLoro(doc, view.state.doc);
              lastEditKind = editKind;
            },
            destroy() {
              unsubscribe();
            },
          };
        },
      }),
    ];
  },
});
