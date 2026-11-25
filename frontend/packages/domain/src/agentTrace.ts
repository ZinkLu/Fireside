// Parse agent messages for the trace viewer.
// ModelMessagesTypeAdapter serializes pydantic-ai messages as { kind, parts: [{ part_kind, content, … }] }.
// Ignore unknown fields and use empty values for missing fields.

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

type Message = Record<string, unknown>;

const asText = (v: unknown): string => (typeof v === "string" ? v : "");

function toMessages(messages: readonly Message[] | null | undefined): Message[] {
  return Array.isArray(messages) ? (messages as Message[]) : [];
}

function partsOf(message: Message): Message[] {
  const raw = message.parts;

  return Array.isArray(raw) ? (raw.filter((p) => typeof p === "object" && p !== null) as Message[]) : [];
}

function partText(part: Message): string {
  const content = asText(part.content);

  if (content) return content;
  // Tool calls supply a name and arguments in place of a content field.
  const tool = asText(part.tool_name);

  if (tool) {
    const args = part.args;
    const brief = typeof args === "string" ? args : args === undefined || args === null ? "" : JSON.stringify(args);

    return `${tool} ${brief}`.trim();
  }

  return "";
}

/** Return thinking parts in message order, or an empty array if none are present. */
export function thinkingSegments(messages: readonly Message[] | null | undefined): TraceThinking[] {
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
export function messageTimeline(messages: readonly Message[] | null | undefined): TraceMessageView[] {
  return toMessages(messages).map((message, index) => ({
    index,
    role: message.kind === "response" ? "response" : "request",
    parts: partsOf(message).map((part) => ({ kind: asText(part.part_kind), text: partText(part) })),
  }));
}
