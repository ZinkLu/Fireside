import type { FiresideClient } from "./client";
import { ApiError, errorFromResponse } from "./errors";
import type { components } from "./generated";
import { createSseParser } from "./sse";

export type AuthoringMessageInput = components["schemas"]["fireside_server__routers__authoring__MessageIn"];
export type AuthoringMessageResult = components["schemas"]["MessageResult"];
export type AuthoringStreamEvent =
  | { type: "status"; message: string }
  | { type: "answer"; content: string };

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** 断流后的只读确认最多等五秒，包括响应正文；失败时保留原始发送错误。 */
export async function readAuthoringSessionAfterDisconnect(
  client: FiresideClient,
  sessionId: string,
  signal?: AbortSignal,
): Promise<components["schemas"]["SessionDetail"] | undefined> {
  const controller = new AbortController();
  const onAbort = () => { controller.abort(); };
  signal?.addEventListener("abort", onAbort, { once: true });
  if (signal?.aborted) controller.abort();
  const timer = setTimeout(onAbort, 5000);
  try {
    const response = await (client.options.fetch ?? fetch)(client.url(`/authoring/sessions/${encodeURIComponent(sessionId)}`), {
      headers: { ...client.authHeaders(), Accept: "application/json" },
      signal: controller.signal,
    });
    if (!response.ok) return undefined;
    return await response.json() as components["schemas"]["SessionDetail"];
  } catch {
    return undefined;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
    controller.abort();
  }
}

/** 一次提交对应一次生成；正文是累计快照，断流不自动重试，避免重复写入。 */
export async function streamAuthoringMessage(
  client: FiresideClient,
  sessionId: string,
  body: AuthoringMessageInput,
  onEvent: (event: AuthoringStreamEvent) => void,
  options: { signal?: AbortSignal } = {},
): Promise<AuthoringMessageResult> {
  const controller = new AbortController();
  const timeout = { hit: false };
  let timer: ReturnType<typeof setTimeout> | undefined;
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  const resetTimeout = () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      timeout.hit = true;
      controller.abort();
    }, client.options.timeoutMs);
  };
  const onAbort = () => { controller.abort(); };
  options.signal?.addEventListener("abort", onAbort, { once: true });
  if (options.signal?.aborted) controller.abort();
  resetTimeout();
  try {
    const response = await (client.options.fetch ?? fetch)(
      client.url(`/authoring/sessions/${encodeURIComponent(sessionId)}/messages/stream`),
      {
        method: "POST",
        headers: { ...client.authHeaders(), Accept: "text/event-stream", "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: controller.signal,
      },
    );
    if (!response.ok) throw await errorFromResponse(response);
    if (!response.body || !response.headers.get("content-type")?.includes("text/event-stream")) {
      throw new ApiError({ code: "C_PARSE", status: response.status });
    }
    reader = response.body.getReader();
    const decoder = new TextDecoder();
    const parser = createSseParser();
    for (;;) {
      const { value, done } = await reader.read();
      if (done) throw new ApiError({ code: "C_NETWORK", status: 0, detail: "回复连接已断开，请重试。" });
      // 心跳也续期，允许模型在工具查询期间暂时不输出正文。
      resetTimeout();
      for (const message of parser.push(decoder.decode(value, { stream: true }))) {
        if (!["status", "answer", "complete", "error"].includes(message.event)) continue;
        let data: unknown;
        try {
          data = JSON.parse(message.data) as unknown;
        } catch {
          throw new ApiError({ code: "C_PARSE", status: response.status });
        }
        if (!isRecord(data)) throw new ApiError({ code: "C_PARSE", status: response.status });
        if (message.event === "error") {
          throw new ApiError({ code: typeof data.code === "string" ? data.code : "E_INTERNAL", status: 0, detail: typeof data.detail === "string" ? data.detail : undefined });
        }
        if (message.event === "status" && typeof data.message === "string") {
          onEvent({ type: "status", message: data.message });
        } else if (message.event === "answer" && typeof data.content === "string") {
          onEvent({ type: "answer", content: data.content });
        } else if (message.event === "complete" && isRecord(data.session) && typeof data.session.id === "string" && isRecord(data.message) && typeof data.message.id === "string" && "proposal" in data) {
          return data as AuthoringMessageResult;
        } else {
          throw new ApiError({ code: "C_PARSE", status: response.status });
        }
      }
    }
  } catch (error) {
    if (timeout.hit) throw new ApiError({ code: "C_TIMEOUT", status: 0 });
    if (options.signal?.aborted || error instanceof ApiError) throw error;
    throw new ApiError({ code: "C_NETWORK", status: 0, detail: error instanceof Error ? error.message : undefined });
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener("abort", onAbort);
    if (reader) {
      await reader.cancel().catch(() => undefined);
      reader.releaseLock();
    }
  }
}
