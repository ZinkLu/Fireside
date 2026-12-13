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


export interface MarkdownBlock { block: ReadingBlock | { kind: "hr" }; final: boolean }

const previewRule = /^\s*(?:(?:[-*_]\s*){3,}|=+)\s*$/;
const thematicBreak = /^\s*(?:---+|\*\*\*+|___+)\s*$/;

export function markdownBlocks(content: string, mode: "reading" | "story" | "preview", streaming = false): MarkdownBlock[] {
  const reading = mode === "reading";
  const preview = mode === "preview";
  const source = reading || preview ? content.replace(/<!--[\s\S]*?-->/g, "") : content;
  const lines = source.replaceAll("\r\n", "\n").split("\n");

  const rule = preview ? previewRule : thematicBreak;

  const fence = (line: string) => {
    if (preview) return /^ {0,3}(`{3,}|~{3,})/.exec(line)?.[1];

    if (reading && line.startsWith("```")) return "```";
  };

  const startsBlock = (line: string) => /^(#{1,6}\s+|>)/.test(line) || listItem.test(line)
    || Boolean(fence(line)) || (!reading && rule.test(line));

  // A delimiter like "| --- | -" is still arriving. Classify it once the line closes.
  const tableStart = (at: number) => {
    const header = lines[at];

    if (!reading || !header.includes("|")) return;
    const rule = lines.at(at + 1);

    if (streaming && at === lines.length - 1 && header.trimStart().startsWith("|")) return "pending";

    if (streaming && at === lines.length - 2 && rule !== undefined && /^[\s|:-]*$/.test(rule)) return "pending";

    if (rule !== undefined && tableRule(rule)) return "table";
  };

  const blocks: MarkdownBlock[] = [];
  let index = 0;

  const append = (block: MarkdownBlock["block"]) => { blocks.push({ block, final: index >= lines.length }); };

  while (index < lines.length) {
    const line = lines[index];

    if (!line.trim()) { index++; continue; }

    if (!reading && rule.test(line)) {
      index++;
      append({ kind: "hr" });
      continue;
    }

    const heading = /^(#{1,6})\s+(.+)$/.exec(line);

    if (heading) {
      index++;
      append({ kind: "heading", level: heading[1].length, text: heading[2] });
      continue;
    }

    const opening = fence(line);

    if (opening) {
      const code: string[] = [];
      const close = new RegExp(`^ {0,3}${opening[0]}{${String(opening.length)},}\\s*$`);
      index++;

      while (index < lines.length && !(preview ? close.test(lines[index]) : lines[index].startsWith(opening))) code.push(lines[index++]);
      index++;
      append({ kind: "code", text: code.join("\n") });
      continue;
    }

    const table = tableStart(index);

    if (table === "pending") {
      if (!line.trimStart().startsWith("|")) append({ kind: "paragraph", text: line });
      break;
    }

    if (table === "table") {
      const headers = tableCells(line);
      const rows: string[][] = [];
      index += 2;

      while (index < lines.length && lines[index].trim() && lines[index].includes("|")) rows.push(tableCells(lines[index++]));
      append({ kind: "table", headers, rows });
      continue;
    }

    if (line.startsWith(">")) {
      const quote: string[] = [];

      while (index < lines.length && lines[index].startsWith(">")) quote.push(lines[index++].replace(/^>\s?/, ""));
      append({ kind: "quote", text: quote.join("\n") });
      continue;
    }

    if (listItem.test(line)) {
      const ordered = /^\s*\d/.test(line);
      const items: string[] = [];

      while (index < lines.length && listItem.test(lines[index]) && /^\s*\d/.test(lines[index]) === ordered) items.push(lines[index++].replace(listItem, "$1"));
      append({ kind: "list", ordered, items });
      continue;
    }

    const paragraph = [line];
    index++;

    while (index < lines.length && lines[index].trim() && !startsBlock(lines[index]) && !tableStart(index)) paragraph.push(lines[index++]);
    const standalone = reading && paragraph.length === 1 ? parseBodyImageBlock(paragraph[0]) : null;

    if (standalone) {
      append({ kind: "image", alt: standalone.alt, assetId: standalone.assetId });
    } else {
      append({ kind: "paragraph", text: paragraph.join("\n") });
    }
  }

  return blocks;
}
