import type { JsonObject, JsonValue } from "./json";

// JSON discriminators stay local: node --test imports this module directly (see keyValues.ts).
const isString = (value: JsonValue): value is string => typeof value === "string";
const isJsonObject = (value: JsonValue): value is JsonObject => typeof value === "object" && value !== null && !Array.isArray(value);

/**
 * Editor document JSON. Node attributes are extension-owned, open JSON objects.
 * Type aliases (not interfaces) so normalized nodes stay assignable to JsonValue.
 */
export type DocumentNode = {
  type: string;
  text?: string;
  attrs?: JsonObject;
  content?: DocumentNode[];
  marks?: DocumentMark[];
};

/** A mark on a document node, with its optional extension-owned attrs. */
export type DocumentMark = {
  type: string;
  attrs?: JsonObject;
};

/** Normalize nullable API fields and reject malformed drafts before they reach the editor. */
export function documentNode(value: JsonValue): DocumentNode | null {
  if (!isJsonObject(value) || !isString(value.type)) return null;
  const result: DocumentNode = { type: value.type };

  if (isString(value.text)) result.text = value.text;

  if (isJsonObject(value.attrs) && Object.keys(value.attrs).length) {
    result.attrs = Object.fromEntries(Object.entries(value.attrs).sort(([left], [right]) => left.localeCompare(right)));
  }

  if (Array.isArray(value.content)) {
    const content: DocumentNode[] = [];

    for (const raw of value.content) {
      const child = documentNode(raw);

      if (child === null) return null;
      content.push(child);
    }

    if (content.length) result.content = content;
  }

  if (Array.isArray(value.marks)) {
    const marks: DocumentNode[] = [];

    for (const raw of value.marks) {
      const mark = documentNode(raw);

      if (mark === null) return null;
      marks.push(mark);
    }

    if (marks.length) {
      result.marks = marks.map(({ type, attrs }) => {
        const entry: DocumentMark = { type };

        if (attrs) entry.attrs = attrs;

        return entry;
      });
    }
  }

  return result;
}
