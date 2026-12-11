import { markdownBlocks, type ReadingBlock } from "./markdownBlocks.ts";
import { markdownSpans } from "./markdownInline.ts";

export type { ReadingBlock } from "./markdownBlocks.ts";

export type { ReadingSpan } from "./markdownInline.ts";

export function readingBlocks(content: string, streaming = false): ReadingBlock[] {
  return markdownBlocks(content, "reading", streaming).flatMap(({ block }) => block.kind === "hr" ? [] : [block]);
}

export function readingSpans(text: string) {
  return markdownSpans(text, "reading");
}
