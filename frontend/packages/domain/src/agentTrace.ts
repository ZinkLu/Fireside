// Agent 调用记录的消息解析（演出记录视图用，design/10-backend/20-agents.md §6）。
// pydantic-ai 消息经 ModelMessagesTypeAdapter 序列化：{ kind, parts: [{ part_kind, content, … }] }。
// 这里只做形状保守的读取：未知字段忽略，缺字段回退空值，绝不抛错。

/** 一段思考片段：来自第 messageIndex 条应答消息的 ThinkingPart。 */
export interface TraceThinking {
  messageIndex: number;
  content: string;
}

/** 时间线上的一个条目：一条消息的角色 + 各部分的友好摘要。 */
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
  // 工具调用没有 content 字段：用工具名与参数摘要
  const tool = asText(part.tool_name);
  if (tool) {
    const args = part.args;
    const brief = typeof args === "string" ? args : args === undefined || args === null ? "" : JSON.stringify(args);
    return `${tool} ${brief}`.trim();
  }
  return "";
}

/** 提取全部思考片段（按消息顺序）；消息为空或形状不符时返回空数组。 */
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

/** 消息时间线：每条消息 → 请求/应答 + 各部分摘要。 */
export function messageTimeline(messages: readonly Message[] | null | undefined): TraceMessageView[] {
  return toMessages(messages).map((message, index) => ({
    index,
    role: message.kind === "response" ? "response" : "request",
    parts: partsOf(message).map((part) => ({ kind: asText(part.part_kind), text: partText(part) })),
  }));
}
