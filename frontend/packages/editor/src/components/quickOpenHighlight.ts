export interface HighlightSpan {
  text: string;
  hit: boolean;
}

/** Split text into matched and unmatched segments for case-insensitive keyword highlighting. */
export function splitHighlight(text: string, query: string): HighlightSpan[] {
  const tokens = query.trim().split(/\s+/).filter(Boolean);

  if (!text || tokens.length === 0) return [{ text, hit: false }];

  const escaped = tokens
    .map((token) => token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .sort((a, b) => b.length - a.length);

  const re = new RegExp(`(${escaped.join("|")})`, "gi");
  const spans: HighlightSpan[] = [];
  let cursor = 0;

  for (const match of text.matchAll(re)) {
    const start = match.index;
    const part = match[0];

    if (!part) continue;

    if (start > cursor) spans.push({ text: text.slice(cursor, start), hit: false });
    spans.push({ text: part, hit: true });
    cursor = start + part.length;
  }

  if (cursor < text.length) spans.push({ text: text.slice(cursor), hit: false });

  return spans.length ? spans : [{ text, hit: false }];
}
