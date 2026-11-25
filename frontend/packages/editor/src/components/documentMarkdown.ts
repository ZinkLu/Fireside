import { Node, type JSONContent } from "@tiptap/core";
import { Markdown, MarkdownManager } from "@tiptap/markdown";
import { TableKit } from "@tiptap/extension-table";
import StarterKit from "@tiptap/starter-kit";
import { documentNode, type DocumentNode } from "@fireside/domain/document";

function defaultWikiLabel(target: string): string {
  const slash = target.lastIndexOf("/");

  if (slash < 0) return target;

  return target.slice(slash + 1).trim() || target;
}

/** Keep the existing wiki syntax intact when an unrelated part of a document changes. */
const WikiReference = Node.create({
  name: "wikiReference",
  priority: 1001,
  inline: true,
  group: "inline",
  content: "text*",
  marks: "",
  addAttributes() {
    return {
      target: { default: "", parseHTML: (element) => element.getAttribute("data-wiki-target") ?? "" },
      entityId: { default: null, parseHTML: (element) => element.getAttribute("data-wiki-entity-id") ?? null },
    };
  },
  parseHTML() { return [{ tag: "a[data-wiki-target]" }, { tag: "span[data-wiki-target]" }]; },
  renderHTML({ node }) {
    const target: unknown = node.attrs.target;
    const entityId: unknown = node.attrs.entityId;
    const name = typeof target === "string" ? target : "";
    const boundId = typeof entityId === "string" && entityId ? entityId : null;

    return [
      "a",
      {
        href: `wiki:${encodeURIComponent(boundId ?? name)}`,
        "data-wiki-target": name,
        ...(boundId ? { "data-wiki-entity-id": boundId } : {}),
        class: "fs-document-wiki-reference",
        title: "编辑时按住 Ctrl 或 ⌘ 点击打开词条",
      },
      0,
    ];
  },
  markdownTokenizer: {
    name: "wikiReference",
    level: "inline",
    start: "[[",
    tokenize(source) {
      const match = /^\[\[([^\]\n]+)\]\]/.exec(source);

      if (!match) return undefined;
      const [rawTarget, ...label] = match[1].split("|");
      const target = rawTarget.trim();

      if (!target) return undefined;

      return { type: "wikiReference", raw: match[0], target, text: label.join("|").trim() || defaultWikiLabel(target) };
    },
  },
  parseMarkdown(token) {
    return {
      type: "wikiReference",
      attrs: { target: typeof token.target === "string" ? token.target : "" },
      content: [{ type: "text", text: token.text ?? "" }],
    };
  },
  renderMarkdown(node: JSONContent) {
    const rawTarget: unknown = node.attrs?.target;
    // Wiki labels are literal text in the shared backend/frontend grammar.
    // Running them through Markdown's inline encoder changes both names and labels.
    const text = (node.content ?? []).map((child) => child.text ?? "").join("");
    const target = typeof rawTarget === "string" && rawTarget ? rawTarget : text;
    let markdown = !text || target === text || defaultWikiLabel(target) === text ? `[[${target}]]` : `[[${target}|${text}]]`;

    for (const mark of [...(node.marks ?? [])].reverse()) {
      if (mark.type === "bold") markdown = `**${markdown}**`;

      if (mark.type === "italic") markdown = `*${markdown}*`;
    }

    return markdown;
  },
});

/** Unsupported imported blocks remain intact as inert text, never parsed as HTML. */
const SourceBlock = Node.create({
  name: "sourceBlock",
  group: "block",
  atom: true,
  addAttributes() { return { markdown: { default: "" } }; },
  parseHTML() { return [{ tag: "pre[data-source-document]" }]; },
  renderHTML({ node }) {
    const markdown: unknown = node.attrs.markdown;

    return ["pre", { "data-source-document": "", class: "fs-document-imported" }, typeof markdown === "string" ? markdown : ""];
  },
  renderMarkdown(node) { return typeof node.attrs?.markdown === "string" ? node.attrs.markdown : ""; },
});

export function documentExtensions(options: { history?: boolean } = {}) {
  return [
    StarterKit.configure({
      // Underlining has no portable Markdown representation.
      underline: false,
      strike: false,
      trailingNode: false,
      ...(options.history === false ? { undoRedo: false } : {}),
      codeBlock: { exitOnTripleEnter: false, exitOnArrowDown: false },
      link: {
        openOnClick: false,
        autolink: false,
        protocols: ["wiki"],
        isAllowedUri: (url) => /^(https?:\/\/|wiki:)/i.test(url),
      },
    }),
    TableKit.configure({ table: { resizable: false } }),
    WikiReference,
    SourceBlock,
  ];
}

function mapAttributes(attributes: Record<string, unknown> | undefined, replace: (text: string) => string) {
  return attributes ? Object.fromEntries(Object.entries(attributes).map(([key, value]) => [key,
    typeof value === "string" ? replace(value) : Array.isArray(value) ? value.map((item: unknown) => typeof item === "string" ? replace(item) : item) : value,
  ])) : attributes;
}

/** Tiptap parses enclosing marks onto the label; ProseMirror stores them on the inline node. */
function normalizeWikiMarks(node: JSONContent): JSONContent {
  if (node.type === "wikiReference" && node.content?.length === 1 && node.content[0].marks?.length) {
    const {marks, ...label} = node.content[0];

    return {...node, marks, content: [label]};
  }

  return node.content ? {...node, content: node.content.map(normalizeWikiMarks)} : node;
}

function mapDocumentText(
  node: JSONContent,
  replaceText: (text: string) => string,
  replaceAttr: (text: string) => string = replaceText,
  inLiteral = false,
): JSONContent {
  const literal = inLiteral
    || node.type === "codeBlock"
    || node.type === "sourceBlock"
    || node.type === "wikiReference"
    || Boolean(node.marks?.some((mark) => mark.type === "code"));

  return {
    ...node,
    ...(node.text === undefined ? {} : { text: (literal ? replaceAttr : replaceText)(node.text) }),
    ...(node.attrs ? { attrs: mapAttributes(node.attrs, replaceAttr) } : {}),
    ...(node.marks ? { marks: node.marks.map((mark) => ({ ...mark, ...(mark.attrs ? { attrs: mapAttributes(mark.attrs, replaceAttr) } : {}) })) } : {}),
    ...(node.content ? { content: node.content.map((child) => mapDocumentText(child, replaceText, replaceAttr, literal)) } : {}),
  };
}

/** Protect literal characters from CommonMark's HTML entity, tilde, and intraword underscore rules. */
function literalCodec(source: string) {
  let prefix = "FIRESIDELITERAL";

  while (source.includes(prefix)) prefix += "X";
  const pattern = new RegExp(`${prefix}(38|60|62|95|126)Z`, "g");

  return {
    encode: (text: string, characters: RegExp) => text.replace(characters, (character) => `${prefix}${String(character.charCodeAt(0))}Z`),
    decode: (text: string) => text.replace(pattern, (_match, code: string) => String.fromCharCode(Number(code))),
  };
}

/**
 * Our persisted dialect renders HTML entities and tildes literally while supporting
 * CommonMark asterisk and underscore emphasis (`*em*`, `_em_`, `**strong**`, `__strong__`).
 * Keep intraword underscores (such as `under_score`) unescaped on serialization while
 * letting standalone literal underscores round-trip cleanly as `\_`.
 */
class DocumentMarkdownManager extends MarkdownManager {
  override parse(markdown: string): JSONContent {
    const codec = literalCodec(markdown);
    const encoded = markdown.replace(/^.*$/gm, (line) => codec.encode(line, /^ {0,3}~{3,}/.test(line) ? /[&]/g : /[&~]/g));

    return normalizeWikiMarks(mapDocumentText(super.parse(encoded), codec.decode));
  }

  override serialize(document: JSONContent): string {
    const codec = literalCodec(JSON.stringify(document));

    const encoded = mapDocumentText(
      document,
      (text) => codec.encode(text, /[&<>~]|(?<=[\p{L}\p{N}])_(?=[\p{L}\p{N}])/gu),
      (text) => codec.encode(text, /[&<>_~]/g),
    );

    return codec.decode(super.serialize(encoded));
  }
}

export function createDocumentMarkdown() {
  return new DocumentMarkdownManager({ extensions: documentExtensions() });
}

function sourceDocument(markdown: string): DocumentNode {
  return { type: "doc", content: [{ type: "sourceBlock", attrs: { markdown } }] };
}

function parseEditableChunk(markdown: string, manager: DocumentMarkdownManager): DocumentNode {
  if (documentNeedsSource(markdown)) return sourceDocument(markdown);

  return documentNode(manager.parse(markdown)) ?? sourceDocument(markdown);
}

/** Keep unsupported blocks local. */
export function documentFromMarkdown(markdown: string): DocumentNode {
  const manager = createDocumentMarkdown();
  const whole = parseEditableChunk(markdown, manager);

  if (whole.content?.[0]?.type !== "sourceBlock") return whole;

  // Reference definitions affect distant paragraphs; keep them together until the codec supports this import.
  if (/^\s*\[[^\]]+\]:/m.test(markdown)) return whole;
  const tokens = manager.instance.lexer(markdown);

  if (tokens.map(token => token.raw).join("") !== markdown) return whole;

  const content = tokens.flatMap(token => {
    const block = token.raw.replace(/^\n+|\n+$/g, "");

    return block.trim() ? parseEditableChunk(block, manager).content ?? [] : [];
  });

  return { type: "doc", content: content.length ? content : [{ type: "paragraph" }] };
}

/** Use the same codec for initial content, updates, insertions and selection offsets. */
export const DocumentMarkdown = Markdown.extend({
  onBeforeCreate() {
    const manager = createDocumentMarkdown();
    this.storage.manager = manager;
    this.editor.markdown = manager;
    this.editor.getMarkdown = () => manager.serialize(this.editor.getJSON());
    const content = this.editor.options.content;

    if (this.editor.options.contentType === "markdown" && typeof content === "string") {
      const parsed = documentFromMarkdown(content);

      if (parsed.content?.length) this.editor.options.content = parsed;
    }
  },
});

/**
 * These constructs cannot safely become editable nodes. Keep them as an inert
 * block so unrelated edits preserve imported source.
 */
export function documentNeedsSource(markdown: string): boolean {
  const prose = markdown.replace(/(`{3,}|~{3,})[^\n]*\n[\s\S]*?\n\1/g, "").replace(/`+[^`]*`+/g, "");

  return /<!--|<\/?[a-z][^>]*>|!\[|^\s*[-+*] \[[ xX]\]|^\s*\[[^\]]+\]:/im.test(prose);
}

/** Detect plain clipboard text that contains deliberate Markdown syntax worth parsing into rich nodes. */
export function shouldParsePastedMarkdown(raw: string): boolean {
  const text = raw.replace(/\r\n?/g, "\n").trim();

  if (!text) return false;

  if (/^#{1,6}\s+\S/m.test(text)) return true;

  if (/^\s*(?:[-*+]|\d+\.)\s+\S/m.test(text)) return true;

  if (/^\s*>\s+\S/m.test(text)) return true;

  if (/^(`{3,}|~{3,})/m.test(text)) return true;

  if (/^\|.+\|\n\|[\s:|-]+\|/m.test(text)) return true;

  if (/^(?:---+|\*\*\*+|___+)$/m.test(text)) return true;

  if (/\[\[[^\]\n]+\]\]/.test(text)) return true;

  if (/\[[^\]\n]+\]\((?:https?:\/\/|wiki:)[^)\s]+\)/i.test(text)) return true;

  if (/\*\*[^*\n]+\*\*|__[^_\n]+__|`[^`\n]+`/.test(text)) return true;

  if (/(?:^|[^\p{L}\p{N}_])_[^_\s][^_\n]*_(?=[^\p{L}\p{N}_]|$)/u.test(text)) return true;

  if (/(?:^|[^*])\*[^*\s][^*\n]*\*(?=[^*]|$)/.test(text)) return true;

  return false;
}
