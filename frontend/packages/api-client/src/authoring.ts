// The server continues generating replies independently of this connection.
// Reconnect with the cumulative reply snapshot. A missing reply or a resync triggers a fresh conversation read.
import { ApiError } from "./errors";
import { isJsonObject, isJsonString } from "./json";
import type { FiresideClient } from "./client";
import type { components } from "./generated";
import type { JsonValue } from "./json";
import type { Realtime, RealtimeDelivery } from "./realtime";

export type AuthoringMessageInput = components["schemas"]["AuthoringMessageIn"];

export type AuthoringMessageResult = components["schemas"]["MessageResult"];

export type AuthoringSessionDetail = components["schemas"]["SessionDetailView"];

export type AuthoringReplyState = components["schemas"]["ReplyState"];

export type AuthoringStreamEvent =
  | { type: "status"; message: string; code?: string; args?: Record<string, string> }
  | { type: "answer"; content: string };

function parseStatusArgs(value: JsonValue): Record<string, string> | undefined {
  if (!isJsonObject(value)) return undefined;
  const entries = Object.entries(value).filter((entry): entry is [string, string] => typeof entry[1] === "string");

  return entries.length > 0 ? Object.fromEntries(entries) : undefined;
}

/** Stable across retries, including plain HTTP on a LAN. */
export function newReplyId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));

  return `reply-${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}

/** Read the response and its body within five seconds when reconciling an interrupted stream. */
export async function readAuthoringSessionAfterDisconnect(
  client: FiresideClient,
  sessionId: string,
  signal?: AbortSignal,
): Promise<AuthoringSessionDetail | undefined> {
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

    // SAFETY: A successful GET /authoring/sessions/{id} (response.ok checked above) answers with the
    // generated SessionDetailView schema, so the decoded JSON body has that contract.
    return await response.json() as AuthoringSessionDetail;
  } catch {
    return undefined;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
    controller.abort();
  }
}

interface FollowOptions {
  signal?: AbortSignal;
  /** Send this message before waiting for its reply. */
  send?: AuthoringMessageInput;
}

const disconnected = () => new ApiError({ code: "C_NETWORK", status: 0, detail: "The reply connection closed before completion." });

/** Forward progress and answer frames until the reply completes or fails. */
function followReply(
  client: FiresideClient,
  rt: Realtime,
  sessionId: string,
  replyId: string,
  onEvent: (event: AuthoringStreamEvent) => void,
  options: FollowOptions,
): Promise<AuthoringMessageResult> {
  return new Promise<AuthoringMessageResult>((resolve, reject) => {
    let settled = false;
    let accepted = !options.send;
    let idle: ReturnType<typeof setTimeout> | undefined;
    let lastStatus = "";
    let lastAnswer = "";

    const finish = (settle: () => void) => {
      if (settled) return;
      settled = true;
      clearTimeout(idle);
      options.signal?.removeEventListener("abort", onAbort);
      subscription.close();
      settle();
    };

    const fail = (cause: unknown) => { finish(() => { reject(cause instanceof Error ? cause : new Error(String(cause))); }); };

    const status = (message: string, code?: string, args?: Record<string, string>) => {
      if (!message && !code) return;
      const key = JSON.stringify([message, code ?? "", args ?? null]);

      if (key === lastStatus) return;
      lastStatus = key;
      const event: AuthoringStreamEvent = { type: "status", message };

      if (code) event.code = code;

      if (args) event.args = args;
      onEvent(event);
    };

    const answer = (content: string) => { if (content && content !== lastAnswer) { lastAnswer = content; onEvent({ type: "answer", content }); } };

    const apply = (state: AuthoringReplyState) => {
      if (state.status === "running") {
        status(state.status_message, state.status_code ?? undefined, state.status_args ?? undefined);
        answer(state.answer);
      } else if (state.status === "succeeded" && state.result) {
        const result = state.result;
        finish(() => { resolve(result); });
      } else if (state.error) {
        fail(new ApiError({ code: state.error.code, status: 0, detail: state.error.detail }));
      } else {
        fail(disconnected());
      }
    };

    // Read the session to establish whether the server still has the reply when its snapshot is incomplete.
    const reread = async () => {
      const detail = await readAuthoringSessionAfterDisconnect(client, sessionId, options.signal);

      if (settled) return;

      if (!detail) {
        fail(new ApiError({ code: "C_TIMEOUT", status: 0 }));

        return;
      }

      if (detail.latest_reply?.reply_id === replyId) {
        apply(detail.latest_reply);
        armIdle();
      } else {
        fail(disconnected());
      }
    };

    const armIdle = () => {
      clearTimeout(idle);
      idle = setTimeout(() => { void reread(); }, client.options.timeoutMs);
    };

    const onAbort = () => {
      const reason: unknown = options.signal?.reason;
      fail(reason instanceof Error ? reason : new DOMException("The operation was aborted.", "AbortError"));
    };

    const handle = (e: RealtimeDelivery) => {
      if (settled) return;

      if (e.type === "stream.resync") {
        void reread();

        return;
      }

      const data = e.data;
      const payload = isJsonObject(data.payload) ? data.payload : undefined;

      if (e.type === "reply.snapshot") {
        if (data.reply_id === replyId && payload) {
          // SAFETY: payload arrives in a reply.snapshot realtime frame; the server serializes the
          // generated ReplyState schema (backend contract) into it, and reply_id was matched above.
          apply(payload as AuthoringReplyState);
        } else if (accepted) void reread();

        return;
      }

      if (data.reply_id !== replyId || !payload) return;
      armIdle();

      if (e.type === "reply.status" && (isJsonString(payload.message) || isJsonString(payload.code))) {
        status(
          isJsonString(payload.message) ? payload.message : "",
          isJsonString(payload.code) ? payload.code : undefined,
          parseStatusArgs(payload.args),
        );
      }
      else if (e.type === "reply.answer" && isJsonString(payload.content)) answer(payload.content);
      else if (e.type === "reply.complete") {
        finish(() => {
          // SAFETY: payload arrives in a reply.complete realtime frame; the server serializes the
          // generated MessageResult schema (backend contract) into it, and reply_id was matched above.
          resolve(payload as AuthoringMessageResult);
        });
      }
      else if (e.type === "reply.error") {
        fail(new ApiError({ code: isJsonString(payload.code) ? payload.code : "E_INTERNAL", status: 0, detail: isJsonString(payload.detail) ? payload.detail : undefined }));
      }
    };

    const subscription = rt.subscribe({ kind: "authoring", id: sessionId }, {}, handle);
    subscription.onState((s, info) => { if (s === "closed") fail(info?.error ?? disconnected()); });

    if (subscription.state === "closed") {
      fail(disconnected());

      return;
    }

    options.signal?.addEventListener("abort", onAbort, { once: true });

    if (options.signal?.aborted) {
      onAbort();

      return;
    }

    armIdle();

    if (options.send) {
      // Register the subscription before sending so the first reply frame cannot race the listener.
      rt.sendReply({ type: "authoring.send", reply_id: replyId, session_id: sessionId, message: options.send }).then((ack) => {
        accepted = true;
        apply(ack.reply);
      }, fail);
    }
  });
}

/** Send a message and await the server-side reply. */
export function streamAuthoringMessage(
  client: FiresideClient,
  rt: Realtime,
  sessionId: string,
  body: AuthoringMessageInput,
  onEvent: (event: AuthoringStreamEvent) => void,
  options: { signal?: AbortSignal; replyId?: string } = {},
): Promise<AuthoringMessageResult> {
  return followReply(client, rt, sessionId, options.replyId ?? newReplyId(), onEvent, { signal: options.signal, send: body });
}

/** Resume observing the latest reply from session detail after navigation. */
export function followAuthoringReply(
  client: FiresideClient,
  rt: Realtime,
  sessionId: string,
  replyId: string,
  onEvent: (event: AuthoringStreamEvent) => void,
  options: { signal?: AbortSignal } = {},
): Promise<AuthoringMessageResult> {
  return followReply(client, rt, sessionId, replyId, onEvent, { signal: options.signal });
}

/** Explicitly cancel server generation. */
export function cancelAuthoringReply(rt: Realtime, replyId: string): void {
  rt.cancelReply(replyId);
}
