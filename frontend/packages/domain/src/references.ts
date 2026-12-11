import { markdownBlocks } from "./markdownBlocks.ts";
import { markdownSpans, type DocumentSpan } from "./markdownInline.ts";

export type { DocumentSpan } from "./markdownInline.ts";

/** Explicit links only. Matching is limited to the current world's visible, active entries. */
export interface DocumentEntry { id: string; container_id: string; name: string; aliases: readonly string[] }

export function documentSpans(text: string): DocumentSpan[] {
  return markdownSpans(text, "document");
}

/** Plain author-facing preview; source Markdown remains unchanged when a library card is shown. */
export function markdownPreview(content: string): string {
  const inline = (text: string): string => {
    const spans = documentSpans(text);

    return spans.map((span, index) => {
      if (span.kind === "code") return span.text;

      if (span.kind !== "text") return inline(span.text);

      // Markdown images contribute their caption, without the image marker or URL.
      return span.text.endsWith("!") && spans[index + 1]?.kind === "link" ? span.text.slice(0, -1) : span.text;
    }).join("");
  };

  const plainLine = (line: string) => inline(line.replace(/^ {0,3}(?:> ?)+/, "")
    .replace(/^ {0,3}#{1,6}\s+(.+?)(?:\s+#+)?\s*$/, "$1")
    .replace(/^\s*(?:[-+*]|\d+[.)])\s+(?:\[[ xX]\]\s+)?/, ""));

  return markdownBlocks(content, "preview").flatMap(({ block }) => {
    if (block.kind === "code") return [block.text];

    if (block.kind === "list") return block.items.map(item => inline(item.replace(/^\[[ xX]\]\s+/, "")));

    if (block.kind === "heading") return [inline(block.text.replace(/\s+#+\s*$/, ""))];

    if (block.kind === "paragraph" || block.kind === "quote") return block.text.split("\n").map(plainLine);

    return [];
  }).join(" ").replace(/\s+/g, " ").trim();
}

export type DocumentLink = { kind: "entry"; id: string } | { kind: "external"; href: string } | { kind: "missing" };

export function resolveDocumentLink(target: string, worldId: string, entries: readonly DocumentEntry[]): DocumentLink {
  let name: string;

  try {
    if (target.startsWith("wiki:")) name = decodeURIComponent(target.slice(5));
    else if (/^https?:\/\//i.test(target)) {
      const url = new URL(target);

      return { kind: "external", href: url.href };
    } else return { kind: "missing" };
  } catch { return { kind: "missing" }; }

  if (!name.trim()) return { kind: "missing" };
  const visible = entries.filter((entry) => entry.container_id === worldId);
  const matches = visible.filter((entry) => entry.name === name || entry.aliases.includes(name));

  return matches.length === 1 ? { kind: "entry", id: matches[0].id } : { kind: "missing" };
}

/** Place a small action toward the viewport interior, clear of the selection endpoint. */
export function selectionActionPosition(x: number, y: number, width: number, height: number, actionWidth = 148, actionHeight = 40) {
  const margin = 8;
  const left = x > width / 2 ? x - actionWidth - margin : x + margin;
  const top = y > height / 2 ? y - actionHeight - margin : y + margin;

  return { left: Math.max(margin, Math.min(left, width - actionWidth - margin)), top: Math.max(margin, Math.min(top, height - actionHeight - margin)) };
}
