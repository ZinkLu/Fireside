/** Explicit links only. Matching is limited to the current world's visible, active entries. */
export interface DocumentEntry { id: string; container_id: string; name: string; aliases: readonly string[] }

export type DocumentSpan = { kind: "text" | "code" | "strong" | "em"; text: string } | { kind: "link"; text: string; target: string };

export function documentSpans(text: string): DocumentSpan[] {
  const spans: DocumentSpan[] = [];
  const pattern = /\\([\\[\]*_`])|`([^`]+)`|\[\[([^\]\n]+)\]\]|\[([^\]\n]+)\]\(([^\s)]+)\)|\*\*([^*]+)\*\*|(?<![\p{L}\p{N}])__([^_\n]+)__(?![\p{L}\p{N}])|\*([^*]+)\*|(?<![\p{L}\p{N}])_([^_\n]+)_(?![\p{L}\p{N}])/gu;
  let from = 0;

  for (const match of text.matchAll(pattern)) {
    if (match.index > from) spans.push({ kind: "text", text: text.slice(from, match.index) });

    if (match[1]) spans.push({ kind: "text", text: match[1] });
    else if (match[2]) spans.push({ kind: "code", text: match[2] });
    else if (match[3]) {
      const [target, ...label] = match[3].split("|");
      spans.push({ kind: "link", target: `wiki:${target.trim()}`, text: label.join("|").trim() || target.trim() });
    } else if (match[4]) spans.push({ kind: "link", text: match[4], target: match[5] });
    else spans.push({ kind: match[6] || match[7] ? "strong" : "em", text: match[6] || match[7] || match[8] || match[9] });
    from = match.index + match[0].length;
  }

  if (from < text.length) spans.push({ kind: "text", text: text.slice(from) });

  return spans;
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

  const parts: string[] = [];
  let fence = "";

  for (const line of content.replace(/<!--[\s\S]*?-->/g, "").replaceAll("\r\n", "\n").split("\n")) {
    if (fence) {
      if (new RegExp(`^ {0,3}${fence[0]}{${String(fence.length)},}\\s*$`).test(line)) fence = "";
      else parts.push(line);
      continue;
    }

    const opening = /^ {0,3}(`{3,}|~{3,})/.exec(line);

    if (opening) { fence = opening[1]; continue; }

    if (/^\s*(?:(?:[-*_]\s*){3,}|=+)\s*$/.test(line)) continue;

    const text = line.replace(/^ {0,3}(?:> ?)+/, "")
      .replace(/^ {0,3}#{1,6}\s+(.+?)(?:\s+#+)?\s*$/, "$1")
      .replace(/^\s*(?:[-+*]|\d+[.)])\s+(?:\[[ xX]\]\s+)?/, "");

    parts.push(inline(text));
  }

  return parts.join(" ").replace(/\s+/g, " ").trim();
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
