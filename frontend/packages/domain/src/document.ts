/** Editor document JSON. Node attributes are extension-owned, open JSON objects. */
export interface DocumentNode {
  type: string;
  text?: string;
  attrs?: Record<string, unknown>;
  content?: DocumentNode[];
  marks?: { type: string; attrs?: Record<string, unknown> }[];
}

/** Normalize nullable API fields and reject malformed drafts before they reach the editor. */
export function documentNode(value: unknown): DocumentNode | null {
  if (!value || typeof value !== "object" || !("type" in value) || typeof value.type !== "string") return null;
  const source = value as Record<string, unknown>;
  const result: DocumentNode = { type: value.type };

  if (typeof source.text === "string") result.text = source.text;

  if (source.attrs && typeof source.attrs === "object" && !Array.isArray(source.attrs) && Object.keys(source.attrs).length) {
    result.attrs = Object.fromEntries(Object.entries(source.attrs).sort(([left], [right]) => left.localeCompare(right)));
  }

  if (Array.isArray(source.content)) {
    const content = source.content.map(documentNode);

    if (content.some(child => child === null)) return null;

    if (content.length) result.content = content.filter(child => child !== null);
  }

  if (Array.isArray(source.marks)) {
    const marks = source.marks.map(documentNode);

    if (marks.some(mark => mark === null)) return null;

    if (marks.length) result.marks = marks.filter(mark => mark !== null).map(({ type, attrs }) => ({ type, ...(attrs ? { attrs } : {}) }));
  }

  return result;
}
