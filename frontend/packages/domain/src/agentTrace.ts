// Parse agent messages for the trace viewer.
// ModelMessagesTypeAdapter serializes pydantic-ai messages as { kind, parts: [{ part_kind, content, … }] }.
// Ignore unknown fields and use empty values for missing fields.
import type { JsonObject, JsonValue } from "./json";

// JSON discriminators stay local: node --test imports this module directly (see keyValues.ts).
const isString = (value: JsonValue): value is string => typeof value === "string";
const isJsonObject = (value: JsonValue): value is JsonObject => typeof value === "object" && value !== null && !Array.isArray(value);

/** A ThinkingPart from the response at messageIndex. */
export interface TraceThinking {
  messageIndex: number;
  content: string;
}

/** A message role and summaries of its parts. */
export interface TraceMessageView {
  index: number;
  role: "request" | "response";
  parts: { kind: string; text: string }[];
}

/** One serialized pydantic-ai message or message part. */
export type TraceMessage = JsonObject;

const asText = (value: JsonValue): string => (isString(value) ? value : "");

function toMessages(messages: readonly TraceMessage[] | null | undefined): readonly TraceMessage[] {
  return messages ?? [];
}

function partsOf(message: TraceMessage): TraceMessage[] {
  const raw = message.parts;

  return Array.isArray(raw) ? raw.filter(isJsonObject) : [];
}

/** A part's content as text. A prompt sent in pieces reads as its text pieces in order, a blank line apart; a cache
 * point or a file between them adds no text. */
function contentText(content: JsonValue): string {
  if (!Array.isArray(content)) return asText(content);

  return content
    .map((item) => (isJsonObject(item) && item.kind === "text-content" ? asText(item.content) : asText(item)))
    .filter((text) => text !== "")
    .join("\n\n");
}

function partText(part: TraceMessage): string {
  const content = contentText(part.content);

  if (content) return content;
  // Tool calls supply a name and arguments in place of a content field.
  const tool = asText(part.tool_name);

  if (tool) {
    const args = part.args;
    const brief = isString(args) ? args : args === undefined || args === null ? "" : JSON.stringify(args);

    return `${tool} ${brief}`.trim();
  }

  return "";
}

/** Return thinking parts in message order, or an empty array if none are present. */
export function thinkingSegments(messages: readonly TraceMessage[] | null | undefined): TraceThinking[] {
  const out: TraceThinking[] = [];
  toMessages(messages).forEach((message, messageIndex) => {
    for (const part of partsOf(message)) {
      if (part.part_kind === "thinking") {
        const content = asText(part.content);

        if (content) out.push({ messageIndex, content });
      }
    }
  });

  return out;
}

/** Summarize the parts in each request and response. */
export function messageTimeline(messages: readonly TraceMessage[] | null | undefined): TraceMessageView[] {
  return toMessages(messages).map((message, index) => ({
    index,
    role: message.kind === "response" ? "response" : "request",
    parts: partsOf(message).map((part) => ({ kind: asText(part.part_kind), text: partText(part) })),
  }));
}
