import { markdownBlocks } from "./markdownBlocks.ts";
import { markdownSpans, type StoryInlineNode } from "./markdownInline.ts";

export type { StoryInlineNode } from "./markdownInline.ts";

export type StoryBlockNode =
  | { readonly kind: "paragraph"; readonly inlines: readonly StoryInlineNode[] }
  | { readonly kind: "heading"; readonly inlines: readonly StoryInlineNode[] }
  | { readonly kind: "quote"; readonly inlines: readonly StoryInlineNode[] }
  | { readonly kind: "list"; readonly ordered: boolean; readonly items: readonly (readonly StoryInlineNode[])[] }
  | { readonly kind: "hr" };

export function parseStoryInline(text: string, streaming = false): StoryInlineNode[] {
  return markdownSpans(text, "story", streaming);
}

export function parseStoryBlocks(content: string, streaming = false): StoryBlockNode[] {
  const result: StoryBlockNode[] = [];

  for (const { block, final } of markdownBlocks(content, "story", streaming)) {
    if (block.kind === "hr") result.push(block);
    else if (block.kind === "list") {
      result.push({ kind: "list", ordered: block.ordered, items: block.items.map((item, index) =>
        parseStoryInline(item, streaming && final && index === block.items.length - 1)) });
    } else if (block.kind === "heading" || block.kind === "paragraph" || block.kind === "quote") {
      result.push({ kind: block.kind, inlines: parseStoryInline(block.text, streaming && final) });
    }
  }

  return result;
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
