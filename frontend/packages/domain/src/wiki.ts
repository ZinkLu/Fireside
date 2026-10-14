/** Explicit links only. Matching is limited to the current world's visible, active entries. */
export interface WikiEntry { id: string; world_id: string; name: string; aliases: readonly string[]; status?: string }
export type WikiSpan = { kind: "text" | "code" | "strong" | "em"; text: string } | { kind: "link"; text: string; target: string };

export function wikiSpans(text: string): WikiSpan[] {
  const spans: WikiSpan[] = [];
  const pattern = /\\([\\[\]*`])|`([^`]+)`|\[\[([^\]\n]+)\]\]|\[([^\]\n]+)\]\(([^\s)]+)\)|\*\*([^*]+)\*\*|\*([^*]+)\*/g;
  let from = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > from) spans.push({ kind: "text", text: text.slice(from, match.index) });
    if (match[1]) spans.push({ kind: "text", text: match[1] });
    else if (match[2]) spans.push({ kind: "code", text: match[2] });
    else if (match[3]) {
      const [target, ...label] = match[3].split("|");
      spans.push({ kind: "link", target: `wiki:${target.trim()}`, text: label.join("|").trim() || target.trim() });
    } else if (match[4]) spans.push({ kind: "link", text: match[4], target: match[5] });
    else spans.push({ kind: match[6] ? "strong" : "em", text: match[6] || match[7] });
    from = match.index + match[0].length;
  }
  if (from < text.length) spans.push({ kind: "text", text: text.slice(from) });
  return spans;
}

export type WikiLink = { kind: "entry"; id: string } | { kind: "external"; href: string } | { kind: "missing" };
export function resolveWikiLink(target: string, worldId: string, entries: readonly WikiEntry[]): WikiLink {
  let name: string;
  try {
    if (target.startsWith("wiki:")) name = decodeURIComponent(target.slice(5));
    else if (target.startsWith("/worlds/")) {
      const url = new URL(target, "https://wiki.invalid");
      if (decodeURIComponent(url.pathname) !== `/worlds/${worldId}`) return { kind: "missing" };
      name = url.searchParams.get("entity") ?? "";
    } else if (/^https?:\/\//i.test(target)) {
      const url = new URL(target);
      return { kind: "external", href: url.href };
    } else return { kind: "missing" };
  } catch { return { kind: "missing" }; }
  if (!name.trim()) return { kind: "missing" };
  const visible = entries.filter((entry) => entry.world_id === worldId && entry.status !== "archived");
  const exact = visible.find((entry) => entry.id === name);
  if (exact) return { kind: "entry", id: exact.id };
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
