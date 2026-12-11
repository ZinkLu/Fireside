import { parseBodyImageBlock } from "@fireside/domain/bodyImages";

export type ReadingBlock =
  | { kind: "heading"; level: number; text: string }
  | { kind: "paragraph" | "quote" | "code"; text: string }
  | { kind: "image"; alt: string; assetId: string }
  | { kind: "list"; ordered: boolean; items: string[] }
  | { kind: "table"; headers: string[]; rows: string[][] };

const tableCells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
const tableRule = (line: string) => tableCells(line).every((cell) => /^:?-{3,}:?$/.test(cell));
const listItem = /^\s*(?:[-*+] |\d+[.)] )(.+)$/;
const startsBlock = (line: string) => /^(#{1,6} |>|```)/.test(line) || listItem.test(line);

/** Render the server's publication subset as React text; raw HTML is never executed. */
export function readingBlocks(content: string, streaming = false): ReadingBlock[] {
  const lines = content.replace(/<!--[\s\S]*?-->/g, "").replaceAll("\r\n", "\n").split("\n");

  // A delimiter like "| --- | -" is still arriving. Classify it once the line closes.
  const tableStart = (at: number) => {
    const header = lines[at];

    if (!header.includes("|")) return;
    const rule = lines.at(at + 1);

    if (streaming && at === lines.length - 1 && header.trimStart().startsWith("|")) return "pending";

    if (streaming && at === lines.length - 2 && rule !== undefined && /^[\s|:-]*$/.test(rule)) return "pending";

    if (rule !== undefined && tableRule(rule)) return "table";
  };

  const blocks: ReadingBlock[] = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];

    if (!line.trim()) { index++; continue; }

    const heading = /^(#{1,6})\s+(.+)$/.exec(line);

    if (heading) { blocks.push({ kind: "heading", level: heading[1].length, text: heading[2] }); index++; continue; }

    if (line.startsWith("```")) {
      const code: string[] = []; index++;

      while (index < lines.length && !lines[index].startsWith("```")) code.push(lines[index++]);
      blocks.push({ kind: "code", text: code.join("\n") }); index++; continue;
    }

    const table = tableStart(index);

    if (table === "pending") {
      if (!line.trimStart().startsWith("|")) blocks.push({ kind: "paragraph", text: line });
      break;
    }

    if (table === "table") {
      const headers = tableCells(line); const rows: string[][] = []; index += 2;

      while (index < lines.length && lines[index].trim() && lines[index].includes("|")) rows.push(tableCells(lines[index++]));
      blocks.push({ kind: "table", headers, rows }); continue;
    }

    if (line.startsWith(">")) {
      const quote: string[] = [];

      while (index < lines.length && lines[index].startsWith(">")) quote.push(lines[index++].replace(/^>\s?/, ""));
      blocks.push({ kind: "quote", text: quote.join("\n") }); continue;
    }

    if (listItem.test(line)) {
      const ordered = /^\s*\d/.test(line); const items: string[] = [];

      while (index < lines.length && listItem.test(lines[index]) && /^\s*\d/.test(lines[index]) === ordered) items.push(lines[index++].replace(listItem, "$1"));
      blocks.push({ kind: "list", ordered, items }); continue;
    }

    const paragraph = [line]; index++;

    while (index < lines.length && lines[index].trim() && !startsBlock(lines[index]) && !tableStart(index)) paragraph.push(lines[index++]);
    const standalone = paragraph.length === 1 ? parseBodyImageBlock(paragraph[0]) : null;

    if (standalone) {
      blocks.push({ kind: "image", alt: standalone.alt, assetId: standalone.assetId });
    } else {
      blocks.push({ kind: "paragraph", text: paragraph.join("\n") });
    }
  }

  return blocks;
}

export interface ReadingSpan { kind: "text" | "strong" | "em" | "code"; text: string }

export function readingSpans(text: string): ReadingSpan[] {
  const parts: ReadingSpan[] = [];
  const pattern = /\*\*([^*]+)\*\*|(?<![\p{L}\p{N}])__([^_\n]+)__(?![\p{L}\p{N}])|\*([^*]+)\*|(?<![\p{L}\p{N}])_([^_\n]+)_(?![\p{L}\p{N}])|`([^`]+)`/gu;
  let from = 0;

  for (const match of text.matchAll(pattern)) {
    if (match.index > from) parts.push({ kind: "text", text: text.slice(from, match.index) });
    parts.push({
      kind: match[1] || match[2] ? "strong" : match[3] || match[4] ? "em" : "code",
      text: match[1] || match[2] || match[3] || match[4] || match[5],
    });
    from = match.index + match[0].length;
  }

  if (from < text.length) parts.push({ kind: "text", text: text.slice(from) });

  return parts;
}
