/** Lightweight, HTML-safe Markdown parser and visible-character slicer for story prose and streaming text. */

export type StoryInlineNode =
  | { readonly kind: "text"; readonly text: string }
  | { readonly kind: "strong"; readonly text: string }
  | { readonly kind: "em"; readonly text: string }
  | { readonly kind: "strong-em"; readonly text: string }
  | { readonly kind: "del"; readonly text: string }
  | { readonly kind: "code"; readonly text: string };

export type StoryBlockNode =
  | { readonly kind: "paragraph"; readonly inlines: readonly StoryInlineNode[] }
  | { readonly kind: "heading"; readonly inlines: readonly StoryInlineNode[] }
  | { readonly kind: "quote"; readonly inlines: readonly StoryInlineNode[] }
  | { readonly kind: "list"; readonly ordered: boolean; readonly items: readonly (readonly StoryInlineNode[])[] }
  | { readonly kind: "hr" };

const INLINE_PATTERN = /\\([\\*_~`])|\*\*\*([^*\n]+)\*\*\*|\*\*([^*\n]+)\*\*|(?<![\p{L}\p{N}])__([^_\n]+)__(?![\p{L}\p{N}])|\*([^*\n]+)\*|(?<![\p{L}\p{N}])_([^_\n]+)_(?![\p{L}\p{N}])|~~([^~\n]+)~~|`([^`\n]+)`/gu;

const LIST_ITEM_PATTERN = /^\s*(?:[-*+] |\d+[.)] )(.+)$/;
const HR_PATTERN = /^\s*(?:---+|\*\*\*+|___+)\s*$/;

const TRAILING_STREAM_PATTERNS: readonly { readonly re: RegExp; readonly kind: StoryInlineNode["kind"] }[] = [
  { re: /\*\*\*([^*\n]*)$/u, kind: "strong-em" },
  { re: /\*\*([^*\n]*)$/u, kind: "strong" },
  { re: /(?<![\p{L}\p{N}])__([^_\n]*)$/u, kind: "strong" },
  { re: /~~([^~\n]*)$/u, kind: "del" },
  { re: /`([^`\n]*)$/u, kind: "code" },
  { re: /\*([^*\n]*)$/u, kind: "em" },
  { re: /(?<![\p{L}\p{N}])_([^_\n]*)$/u, kind: "em" },
];

function appendPlain(target: StoryInlineNode[], text: string): void {
  if (!text) return;
  const last = target.at(-1);

  if (last?.kind === "text") {
    target[target.length - 1] = { kind: "text", text: last.text + text };

    return;
  }

  target.push({ kind: "text", text });
}

function appendStreamingTail(target: StoryInlineNode[], tail: string): void {
  if (!tail) return;

  for (const { re, kind } of TRAILING_STREAM_PATTERNS) {
    const match = re.exec(tail);

    if (!match) continue;
    const prefix = tail.slice(0, match.index);
    const inner = match[1];
    appendPlain(target, prefix);

    // Hold a lone opening delimiter until at least one visible character arrives.
    if (inner) target.push({ kind, text: inner });

    return;
  }

  // Strip a trailing lone backslash escape while streaming.
  const clean = tail.endsWith("\\") ? tail.slice(0, -1) : tail;
  appendPlain(target, clean);
}

/** Parse inline Markdown spans safely without executing HTML. When streaming, unclosed trailing markers avoid flicker. */
export function parseStoryInline(text: string, streaming = false): StoryInlineNode[] {
  const nodes: StoryInlineNode[] = [];
  let cursor = 0;

  for (const match of text.matchAll(INLINE_PATTERN)) {
    const index = match.index;

    if (index > cursor) appendPlain(nodes, text.slice(cursor, index));

    if (match[1]) {
      appendPlain(nodes, match[1]);
    } else if (match[2]) {
      nodes.push({ kind: "strong-em", text: match[2] });
    } else if (match[3] || match[4]) {
      nodes.push({ kind: "strong", text: match[3] || match[4] });
    } else if (match[5] || match[6]) {
      nodes.push({ kind: "em", text: match[5] || match[6] });
    } else if (match[7]) {
      nodes.push({ kind: "del", text: match[7] });
    } else if (match[8]) {
      nodes.push({ kind: "code", text: match[8] });
    }

    cursor = index + match[0].length;
  }

  const tail = text.slice(cursor);

  if (tail) {
    if (streaming) appendStreamingTail(nodes, tail);
    else appendPlain(nodes, tail);
  }

  return nodes;
}

function startsStoryBlock(line: string): boolean {
  return /^(#{1,6}\s+|>)/.test(line) || LIST_ITEM_PATTERN.test(line) || HR_PATTERN.test(line);
}

/** Parse calm literary block Markdown (paragraphs, quotes, lists, headings, rules) for narration. */
export function parseStoryBlocks(content: string, streaming = false): StoryBlockNode[] {
  const lines = content.replaceAll("\r\n", "\n").split("\n");
  const blocks: StoryBlockNode[] = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];

    if (!line.trim()) {
      index += 1;
      continue;
    }

    if (HR_PATTERN.test(line)) {
      blocks.push({ kind: "hr" });
      index += 1;
      continue;
    }

    const heading = /^(#{1,6})\s+(.+)$/.exec(line);

    if (heading) {
      const isLast = index === lines.length - 1;
      blocks.push({ kind: "heading", inlines: parseStoryInline(heading[2], streaming && isLast) });
      index += 1;
      continue;
    }

    if (line.startsWith(">")) {
      const quoteLines: string[] = [];

      while (index < lines.length && lines[index].startsWith(">")) {
        quoteLines.push(lines[index].replace(/^>\s?/, ""));
        index += 1;
      }

      const isLast = index >= lines.length;
      blocks.push({ kind: "quote", inlines: parseStoryInline(quoteLines.join("\n"), streaming && isLast) });
      continue;
    }

    if (LIST_ITEM_PATTERN.test(line)) {
      const ordered = /^\s*\d/.test(line);
      const rawItems: string[] = [];

      while (index < lines.length && LIST_ITEM_PATTERN.test(lines[index]) && /^\s*\d/.test(lines[index]) === ordered) {
        rawItems.push(lines[index].replace(LIST_ITEM_PATTERN, "$1"));
        index += 1;
      }

      const isLastBlock = index >= lines.length;

      blocks.push({
        kind: "list",
        ordered,
        items: rawItems.map((item, itemIdx) =>
          parseStoryInline(item, streaming && isLastBlock && itemIdx === rawItems.length - 1)),
      });
      continue;
    }

    const paragraphLines = [line];
    index += 1;

    while (index < lines.length && lines[index].trim() && !startsStoryBlock(lines[index])) {
      paragraphLines.push(lines[index]);
      index += 1;
    }

    const isLast = index >= lines.length;
    blocks.push({ kind: "paragraph", inlines: parseStoryInline(paragraphLines.join("\n"), streaming && isLast) });
  }

  return blocks;
}

function safeCut(text: string, limit: number): number {
  const n = Math.min(Math.max(0, Math.floor(limit)), text.length);

  if (n > 0 && n < text.length) {
    const code = text.charCodeAt(n - 1);

    if (code >= 0xd800 && code <= 0xdbff) return n + 1;
  }

  return n;
}

/** Count visible rendered characters across inline nodes (excluding Markdown syntax punctuation). */
export function countInlineChars(nodes: readonly StoryInlineNode[]): number {
  let total = 0;

  for (const node of nodes) total += node.text.length;

  return total;
}

/** Count visible rendered characters across block nodes. */
export function countBlockChars(blocks: readonly StoryBlockNode[]): number {
  let total = 0;

  for (const block of blocks) {
    if (block.kind === "hr") continue;

    if (block.kind === "list") {
      for (const item of block.items) total += countInlineChars(item);
    } else {
      total += countInlineChars(block.inlines);
    }
  }

  return total;
}

/** Slice parsed inline nodes to at most `limit` visible characters without breaking surrogate pairs. */
export function sliceInlineNodes(nodes: readonly StoryInlineNode[], limit: number): StoryInlineNode[] {
  if (limit <= 0) return [];
  const out: StoryInlineNode[] = [];
  let remaining = limit;

  for (const node of nodes) {
    if (remaining <= 0) break;

    if (node.text.length <= remaining) {
      out.push(node);
      remaining -= node.text.length;
    } else {
      const cut = safeCut(node.text, remaining);

      if (cut > 0) out.push({ kind: node.kind, text: node.text.slice(0, cut) });
      remaining = 0;
    }
  }

  return out;
}

/** Slice parsed block nodes to at most `limit` visible characters for flicker-free progressive reveal. */
export function sliceStoryBlocks(blocks: readonly StoryBlockNode[], limit: number): StoryBlockNode[] {
  if (limit <= 0) return [];
  const out: StoryBlockNode[] = [];
  let remaining = limit;

  for (const block of blocks) {
    if (remaining <= 0) break;

    if (block.kind === "hr") {
      out.push(block);
      continue;
    }

    if (block.kind === "list") {
      const items: StoryInlineNode[][] = [];

      for (const item of block.items) {
        if (remaining <= 0) break;
        const count = countInlineChars(item);

        if (count <= remaining) {
          items.push([...item]);
          remaining -= count;
        } else {
          const sliced = sliceInlineNodes(item, remaining);

          if (sliced.length > 0) items.push(sliced);
          remaining = 0;
        }
      }

      if (items.length > 0) out.push({ kind: "list", ordered: block.ordered, items });
    } else {
      const count = countInlineChars(block.inlines);

      if (count <= remaining) {
        out.push(block);
        remaining -= count;
      } else {
        const sliced = sliceInlineNodes(block.inlines, remaining);

        if (sliced.length > 0) out.push({ kind: block.kind, inlines: sliced });
        remaining = 0;
      }
    }
  }

  return out;
}
