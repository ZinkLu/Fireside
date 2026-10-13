import type { Branch, Quote, RedraftResult, TimelineView } from "@fireside/api-client";
import { isApiError } from "@fireside/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { refreshTimelineCache } from "../entities/timelineRefresh";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { useChannelScope } from "../shared/view/channelScope";
import { useConfirmation } from "../shared/ui/confirmation";

export function useBranchActions(onNavigate?: (branchId: string) => void) {
  const c = useClient();
  const confirm = useConfirmation();
  const qc = useQueryClient();
  const { channelId } = useChannelScope();
  const keys = [qk.timeline(channelId), ["channels"], ["screen", channelId]];
  const navigateWithFreshTimeline = async (branchId: string) => {
    await refreshTimelineCache(qc, qk.timeline(channelId), (signal) => c.GET<TimelineView>(`/channels/${channelId}/timeline`, { signal }));
    onNavigate?.(branchId);
  };
  return {
    /** 从某幕开平行线；超并行上限时询问后 force */
    create: useAction(
      async (v: { fromActId: string; name?: string }) => {
        const make = (force: boolean) =>
          c.POST<Branch>(`/channels/${channelId}/branches`, { body: { from_act_id: v.fromActId, name: v.name }, query: { force: force || undefined } });
        try {
          return await make(false);
        } catch (e) {
          if (isApiError(e) && e.code === "E_PARALLEL_LIMIT" && await confirm({ title: "超过同时推进的故事线上限", message: "同时推进的故事线已到上限。再开一条，每幕花费会更高；仍要继续吗？", confirmLabel: "仍然分出" })) return make(true);
          throw e;
        }
      },
      { invalidate: keys, onSuccess: (b) => navigateWithFreshTimeline(b.id) },
    ),
    redraft: useAction((actId: string) => c.POST<RedraftResult>(`/acts/${actId}/redraft`, { body: {} }), {
      invalidate: keys,
      onSuccess: (r) => navigateWithFreshTimeline(r.branch.id),
    }),
    rename: useAction((v: { id: string; name: string }) => c.PATCH(`/branches/${v.id}`, { body: { name: v.name } }), { invalidate: keys }),
    abandon: useAction((id: string) => c.PATCH(`/branches/${id}`, { body: { status: "abandoned" } }), { invalidate: keys }),
    setCanon: useAction((id: string) => c.PUT(`/channels/${channelId}/canon`, { body: { branch_id: id } }), { invalidate: keys }),
    advanceQuote: useAction((v: { id: string; acts: number }) => c.POST<Quote>(`/branches/${v.id}/advance`, { body: { acts: v.acts, auto_commit: false, dry_run: true } })),
    advance: useAction(
      (v: { id: string; acts: number; budget?: number }) =>
        c.POST<{ task_id: string }>(`/branches/${v.id}/advance`, { body: { acts: v.acts, auto_commit: false, budget_usd_micros: v.budget } }),
      { invalidate: keys, successText: "已开始自动推进" },
    ),
  };
}
