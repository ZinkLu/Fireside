import type { Editor } from "@tiptap/core";
import { emptyTable, insertBlock } from "./documentFormat";

export interface DocumentMention {
  id: string;
  label: string;
  aliases?: readonly string[];
  /** Folder path (when disambiguating local duplicates) or external world name. */
  detail?: string;
  /** Canonical Markdown target (bare name when unique, `Folder/Name` when duplicated). */
  target?: string;
  /** True when `id` is already a local EntityId inside this container. */
  local?: boolean;
  docType?: string;
  /** Resolved portrait URL of the document, when it carries one. */
  avatarUrl?: string | null;
}

export type DocumentCommandId = "paragraph" | "heading1" | "heading2" | "heading3" | "bullet" | "number" | "quote" | "divider" | "table";

interface Command { id: DocumentCommandId; label: string; detail: string; icon: string; terms: string; run: (editor: Editor) => void }

/** One set of block commands for the `/` menu and the format bar. */
export const documentCommands: readonly Command[] = [
  { id: "paragraph", label: "正文", detail: "普通段落", icon: "T", terms: "text paragraph", run: (editor) => { editor.chain().focus().setParagraph().run(); } },
  { id: "heading1", label: "一级标题", detail: "大标题", icon: "H₁", terms: "heading title h1", run: (editor) => { editor.chain().focus().setHeading({ level: 1 }).run(); } },
  { id: "heading2", label: "二级标题", detail: "章节标题", icon: "H₂", terms: "heading subtitle h2", run: (editor) => { editor.chain().focus().setHeading({ level: 2 }).run(); } },
  { id: "heading3", label: "三级标题", detail: "小标题", icon: "H₃", terms: "heading h3", run: (editor) => { editor.chain().focus().setHeading({ level: 3 }).run(); } },
  { id: "bullet", label: "无序列表", detail: "列出相关内容", icon: "≡", terms: "bullet list", run: (editor) => { editor.chain().focus().toggleBulletList().run(); } },
  { id: "number", label: "有序列表", detail: "按顺序列出内容", icon: "1.", terms: "number ordered list", run: (editor) => { editor.chain().focus().toggleOrderedList().run(); } },
  { id: "quote", label: "引用", detail: "引文与说明", icon: "❝", terms: "quote blockquote", run: (editor) => { editor.chain().focus().toggleBlockquote().run(); } },
  { id: "divider", label: "分隔线", detail: "分开两个段落", icon: "—", terms: "divider horizontal rule", run: (editor) => { insertBlock(editor, { type: "horizontalRule" }, "after"); } },
  { id: "table", label: "表格", detail: "三列表格，第一行是表头", icon: "⊞", terms: "table grid", run: (editor) => { insertBlock(editor, emptyTable(), "inside"); } },
];

export function documentCommand(id: DocumentCommandId): Command {
  const command = documentCommands.find((item) => item.id === id);

  if (!command) throw new Error(`Unknown document command: ${id}`);

  return command;
}

export interface Suggestion { kind: "command" | "mention"; from: number; to: number; query: string; left: number; top: number }

export interface SuggestionChoice { id: string; label: string; detail: string; icon: string; target?: string; local?: boolean; avatarUrl?: string | null }

/** Node attrs of an inserted document reference; `entityId` is omitted for external targets. */
interface DocumentReferenceAttrs {
  target: string;
  entityId?: string;
}

/** An open `/` or `@` menu at the caret, positioned below it and kept inside the viewport. */
export function suggestionAt(editor: Editor): Suggestion | null {
  if (!editor.isEditable || !editor.isFocused || editor.view.composing || !editor.state.selection.empty || editor.isActive("codeBlock") || editor.isActive("code")) return null;
  const { $from, from } = editor.state.selection;
  const before = $from.parent.textBetween(0, $from.parentOffset, undefined, "￼");
  const command = /(?:^|\s)\/([^/\n]*)$/.exec(before);
  // Chinese prose does not separate words with spaces; keep @ useful directly
  // after a sentence fragment while avoiding suggestions inside email addresses.
  const mention = /(?:^|[^a-zA-Z0-9_])@([^@\n]*)$/.exec(before);
  const brackets = /\[\[([^[\]\n]*)$/.exec(before);
  const query = brackets?.[1] ?? mention?.[1] ?? command?.[1];

  if (query === undefined || query.length > 40) return null;
  const coords = editor.view.coordsAtPos(from);

  return {
    kind: brackets || mention ? "mention" : "command", from: from - query.length - (brackets ? 2 : 1), to: from, query,
    left: Math.max(12, Math.min(coords.left, window.innerWidth - 316)),
    top: Math.max(12, Math.min(coords.bottom + 8, window.innerHeight - 362)),
  };
}

export function suggestionChoices(suggestion: Suggestion, mentions: readonly DocumentMention[]): readonly SuggestionChoice[] {
  const query = suggestion.query.trim().toLocaleLowerCase();

  if (suggestion.kind === "command") {
    return documentCommands.filter(command => `${command.label} ${command.detail} ${command.terms}`.toLocaleLowerCase().includes(query));
  }

  const matches = mentions.flatMap(mention => {
    const names = [mention.label, ...(mention.aliases ?? []), ...(mention.target ? [mention.target] : [])].map(name => name.toLocaleLowerCase());

    return names.some(name => name.includes(query)) ? [{mention, rank: names.includes(query) ? 0 : 1}] : [];
  });

  return matches.sort((a, b) => a.rank - b.rank).slice(0, 8).map(({mention}) => ({
    ...mention, detail: mention.detail ?? "链接到词条", icon: "@",
  }));
}

export function applySuggestion(editor: Editor, suggestion: Suggestion, choice: SuggestionChoice) {
  if (suggestion.kind === "command") {
    editor.chain().focus().deleteRange({ from: suggestion.from, to: suggestion.to }).run();
    documentCommands.find((command) => command.id === choice.id)?.run(editor);

    return;
  }

  const target = choice.target ?? choice.label;
  const entityId = choice.local ? choice.id : null;
  const attrs: DocumentReferenceAttrs = { target };

  if (entityId) attrs.entityId = entityId;
  editor.chain().focus().insertContentAt({ from: suggestion.from, to: suggestion.to }, [
    { type: "wikiReference", attrs, content: [{ type: "text", text: choice.label }] },
    { type: "text", text: " " },
  ]).run();
}
