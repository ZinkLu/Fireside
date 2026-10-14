// 创作助手回复（30-contracts/02-realtime.md §创作助手回复）：经实时连接发起，在服务端后台生成——断线不打断。
// 进度走 authoring 话题；断线重连后靠订阅快照补齐累计正文；补不齐（resync、快照里没有这条）时重读对话详情。
import { ApiError } from "./errors";
import type { FiresideClient } from "./client";
import type { components } from "./generated";
import type { Realtime, RealtimeDelivery } from "./realtime";

export type AuthoringMessageInput = components["schemas"]["AuthoringMessageIn"];
export type AuthoringMessageResult = components["schemas"]["MessageResult"];
export type AuthoringSessionDetail = components["schemas"]["SessionDetailView"];
export type AuthoringReplyState = components["schemas"]["ReplyState"];
export type AuthoringStreamEvent =
  | { type: "status"; message: string }
  | { type: "answer"; content: string };

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/** 回复编号：重发同一条时不变，服务端据此去重。非安全上下文（局域网 http）也可用。 */
export function newReplyId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return `reply-${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}

/** 断流后的只读确认最多等五秒，包括响应正文；失败时返回 undefined。 */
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
  /** 给出时先发送这条消息（authoring.send），再等它的回复。 */
  send?: AuthoringMessageInput;
}

const disconnected = () => new ApiError({ code: "C_NETWORK", status: 0, detail: "回复连接已断开，请重试。" });

/** 等一条后台回复完成：status / answer 交给 onEvent，complete 返回这一轮对话，error 抛 ApiError。 */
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
    const fail = (error: unknown) => { finish(() => { reject(error instanceof Error ? error : new Error(String(error))); }); };
    const status = (message: string) => { if (message && message !== lastStatus) { lastStatus = message; onEvent({ type: "status", message }); } };
    const answer = (content: string) => { if (content && content !== lastAnswer) { lastAnswer = content; onEvent({ type: "answer", content }); } };
    const apply = (state: AuthoringReplyState) => {
      if (state.status === "running") {
        status(state.status_message);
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
    // 推送补不齐时重读：服务端还记得这条就接着等，否则按断线处理（由调用方再确认是否已保存）。
    const reread = async () => {
      const detail = await readAuthoringSessionAfterDisconnect(client, sessionId, options.signal);
      if (settled) return;
      if (!detail) { fail(new ApiError({ code: "C_TIMEOUT", status: 0 })); return; }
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
      if (e.type === "stream.resync") { void reread(); return; }
      const data = e.data;
      const payload = isRecord(data.payload) ? data.payload : undefined;
      if (e.type === "reply.snapshot") {
        if (data.reply_id === replyId && payload) apply(payload as unknown as AuthoringReplyState);
        else if (accepted) void reread(); // 服务端最近的回复不是这条：可能已过期或进程重启过
        return;
      }
      if (data.reply_id !== replyId || !payload) return;
      armIdle();
      if (e.type === "reply.status" && typeof payload.message === "string") status(payload.message);
      else if (e.type === "reply.answer" && typeof payload.content === "string") answer(payload.content);
      else if (e.type === "reply.complete") finish(() => { resolve(payload as unknown as AuthoringMessageResult); });
      else if (e.type === "reply.error") {
        fail(new ApiError({ code: typeof payload.code === "string" ? payload.code : "E_INTERNAL", status: 0, detail: typeof payload.detail === "string" ? payload.detail : undefined }));
      }
    };
    const subscription = rt.subscribe({ kind: "authoring", id: sessionId }, {}, handle);
    subscription.onState((s, info) => { if (s === "closed") fail(info?.error ?? disconnected()); });
    if (subscription.state === "closed") { fail(disconnected()); return; }
    options.signal?.addEventListener("abort", onAbort, { once: true });
    if (options.signal?.aborted) { onAbort(); return; }
    armIdle();
    if (options.send) {
      // 订阅先于发送登记，服务端按序处理：这条回复的帧不会漏。
      rt.sendReply({ type: "authoring.send", reply_id: replyId, session_id: sessionId, message: options.send }).then((ack) => {
        accepted = true;
        apply(ack.reply);
      }, fail);
    }
  });
}

/** 发送一条消息并等回复；关闭页面或断线都不会打断服务端生成。 */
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

/** 接上一条已在生成的回复（刷新页面或换了标签页后，从对话详情的 latest_reply 得知）。 */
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

/** 显式停止一条回复（断开连接从不停止它）。 */
export function cancelAuthoringReply(rt: Realtime, replyId: string): void {
  rt.cancelReply(replyId);
}
