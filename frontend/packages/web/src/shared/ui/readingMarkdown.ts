export type ReadingBlock =
  | { kind: "heading"; level: number; text: string }
  | { kind: "paragraph" | "quote" | "code"; text: string }
  | { kind: "list"; ordered: boolean; items: string[] }
  | { kind: "table"; headers: string[]; rows: string[][] };

const tableCells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
const tableRule = (line: string) => tableCells(line).every((cell) => /^:?-{3,}:?$/.test(cell));
const listItem = /^\s*(?:[-*+] |\d+[.)] )(.+)$/;
const startsBlock = (line: string) => /^(#{1,6} |>|```)/.test(line) || listItem.test(line);

/** Render the server's publication subset as React text; raw HTML is never executed. */
export function readingBlocks(content: string): ReadingBlock[] {
  const lines = content.replace(/<!--[\s\S]*?-->/g, "").replaceAll("\r\n", "\n").split("\n");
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
    if (line.includes("|") && index + 1 < lines.length && tableRule(lines[index + 1])) {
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
    while (index < lines.length && lines[index].trim() && !startsBlock(lines[index]) && !(lines[index].includes("|") && index + 1 < lines.length && tableRule(lines[index + 1]))) paragraph.push(lines[index++]);
    blocks.push({ kind: "paragraph", text: paragraph.join("\n") });
  }
  return blocks;
}

export interface ReadingSpan { kind: "text" | "strong" | "em" | "code"; text: string }
export function readingSpans(text: string): ReadingSpan[] {
  const parts: ReadingSpan[] = [];
  const pattern = /\*\*([^*]+)\*\*|\*([^*]+)\*|`([^`]+)`/g;
  let from = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > from) parts.push({ kind: "text", text: text.slice(from, match.index) });
    parts.push({ kind: match[1] ? "strong" : match[2] ? "em" : "code", text: match[1] || match[2] || match[3] });
    from = match.index + match[0].length;
  }
  if (from < text.length) parts.push({ kind: "text", text: text.slice(from) });
  return parts;
}
