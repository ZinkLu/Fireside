import { clearStreamAct } from "../shared/api/streamCache";
// 幕与推演的写操作（rehearsal / timeline）。成功后失效相关键；权威状态经 SSE 回流。
import type { ActDetail, NewActBody, RedraftResult, Run, SummaryTask } from "@fireside/api-client";
import type { QueryKey } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { useChannelScope } from "../shared/view/channelScope";

export function useActKeys(actId: string): QueryKey[] {
  const { channelId } = useChannelScope();
  return [["act", actId], ["screen", channelId], qk.timeline(channelId), ["channels"], qk.conflicts(channelId)];
}

export function useOpenAct(branchId: string) {
  const c = useClient();
  const { channelId } = useChannelScope();
  return useAction((body: NewActBody) => c.POST<ActDetail>(`/branches/${branchId}/acts`, { body }), {
    invalidate: [qk.timeline(channelId), ["screen", channelId], ["channels"]],
  });
}

export function useActMutations(actId: string) {
  const c = useClient();
  const keys = useActKeys(actId);
  const opt = { invalidate: keys };
  return {
    patch: useAction((body: Record<string, unknown>) => c.PATCH(`/acts/${actId}`, { body }), opt),
    // 开跑只失效幕详情：稿纸由 SSE 补丁，避免重取快照覆盖在途事件
    run: useAction(() => c.POST<Run>(`/acts/${actId}/runs`, { body: {} }), { invalidate: [["act", actId]] }),
    narrate: useAction((text: string) => c.POST(`/acts/${actId}/narration`, { body: { text } }), opt),
    summary: useAction(() => c.POST<SummaryTask>(`/acts/${actId}/summary`), { ...opt, successText: "正在写总结，写好了会出现在这里" }),
    redo: useAction(() => c.POST<ActDetail>(`/acts/${actId}/redo`), { ...opt, onSuccess: () => { const key = keys.find((item) => item[0] === "screen"); if (key) clearStreamAct(String(key[1]), actId); } }),
    commit: useAction(() => c.POST<ActDetail>(`/acts/${actId}/commit`), opt),
    discard: useAction(() => c.DELETE(`/acts/${actId}`), opt),
    redraft: useAction((name?: string) => c.POST<RedraftResult>(`/acts/${actId}/redraft`, { body: { name } }), opt),
  };
}

export function useRunMutations(actId: string) {
  const c = useClient();
  const keys = useActKeys(actId);
  return {
    cancel: useAction((runId: string) => c.POST<Run>(`/runs/${runId}/cancel`), { invalidate: keys }),
    skip: useAction((v: { runId: string; seatId: string; mode: "skip" | "let_agent" }) =>
      c.POST<Run>(`/runs/${v.runId}/skip-turn`, { body: { seat_id: v.seatId, mode: v.mode } }), { invalidate: keys }),
    humanTurn: useAction((v: { runId: string; seatId: string; speech?: string; action?: string }) =>
      c.POST<Run>(`/runs/${v.runId}/human-turn`, { body: { seat_id: v.seatId, speech: v.speech === "" ? undefined : v.speech, action: v.action === "" ? undefined : v.action } }), { invalidate: keys }),
  };
}
