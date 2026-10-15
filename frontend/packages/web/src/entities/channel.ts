import type {
  ActDetailRestricted, AnyActDetail, Annotation, ChannelSettings, ChannelSummary, Comparison, Conflict, Diagnostics,
  Event, EventGraphParams, EventGraphView, Me, PermissionMatrix, ScreenView, Seat, SlotView, TimelineView, UsageAggregate,
} from "@fireside/api-client";
import { actDepthLabel } from "@fireside/domain";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { qk, type AwaitingState, type LiveBlockState, type RunProgressState } from "../shared/api/qk";
import { useChannelScope } from "../shared/view/channelScope";

export function useMe() {
  const c = useClient();
  return useQuery({ queryKey: qk.me(), queryFn: () => c.GET<Me>("/me"), staleTime: 60_000 });
}
export function useChannels(worldId?: string) {
  const c = useClient();
  return useQuery({ queryKey: qk.channels(worldId), queryFn: () => c.GET<ChannelSummary[]>("/channels", { query: { world: worldId } }) });
}
export function useChannel(id: string) {
  const c = useClient();
  return useQuery({ queryKey: qk.channel(id, c.options.asSeat ?? "author"), queryFn: () => c.GET<ChannelSummary>(`/channels/${id}`) });
}
export function useSeats() {
  const c = useClient();
  const { channelId, asSeat } = useChannelScope();
  return useQuery({ queryKey: qk.seats(channelId, asSeat), queryFn: () => c.GET<Seat[]>(`/channels/${channelId}/seats`) });
}
export function usePermissions(channelId: string) {
  const c = useClient();
  return useQuery({ queryKey: qk.permissions(channelId, c.options.asSeat ?? "author"), queryFn: () => c.GET<PermissionMatrix>(`/channels/${channelId}/permissions`) });
}
export function useChannelSettings(channelId: string) {
  const c = useClient();
  return useQuery({ queryKey: qk.channelSettings(channelId), queryFn: () => c.GET<ChannelSettings>(`/channels/${channelId}/settings`) });
}
/** 作者专用 */
export function useTimeline(enabled = true) {
  const c = useClient();
  const { channelId, viewMode } = useChannelScope();
  return useQuery({
    queryKey: qk.timeline(channelId),
    queryFn: () => c.GET<TimelineView>(`/channels/${channelId}/timeline`),
    enabled: enabled && viewMode.kind === "author",
  });
}
/** 作者视图里把幕 ID 换成「第 N 幕」；未知或角色视图时返回 undefined。 */
export function useActLabel(actId: string | null | undefined): string | undefined {
  const timeline = useTimeline(Boolean(actId));
  const act = actId ? timeline.data?.acts.find((item) => item.id === actId) : undefined;
  return act ? actDepthLabel(act.depth) : undefined;
}
/** branch 为空时由服务端取正传。 */
export function useScreen(branch: string | undefined, enabled = true, focusActId?: string) {
  const c = useClient();
  const { channelId, asSeat } = useChannelScope();
  const qc = useQueryClient();
  const key = [...qk.screen(channelId, branch ?? "canon", asSeat), "window", focusActId ?? "latest"];
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => c.GET<ScreenView>(`/channels/${channelId}/screen`, { query: { branch, limit_acts: 6, focus_act_id: focusActId }, signal }),
    enabled,
  });
  const older = useQuery({
    queryKey: [...key, "older", query.data?.window?.before_depth],
    queryFn: async ({ signal }) => {
      const page = await c.GET<ScreenView>(`/channels/${channelId}/screen`, { query: { branch, limit_acts: 6, before_depth: query.data?.window?.before_depth }, signal });
      qc.setQueryData<ScreenView>(key, (current) => current ? {
        ...current, window: page.window,
        acts: [...page.acts, ...current.acts.filter((block) => !page.acts.some((older) => older.act.id === block.act.id))].sort((a, b) => a.act.depth - b.act.depth),
      } : page);
      return page;
    },
    enabled: false,
  });
  return { ...query, hasMore: query.data?.window?.has_more === true, loadOlder: () => { void older.refetch(); }, fetchOlder: older.refetch, loadingOlder: older.isFetching, olderError: older.error };
}
export function useActDetail(actId: string | null | undefined) {
  const c = useClient();
  const { asSeat } = useChannelScope();
  return useQuery({
    queryKey: qk.act(actId ?? "", asSeat),
    queryFn: () => c.GET<AnyActDetail>(`/acts/${String(actId)}`),
    enabled: Boolean(actId),
  });
}
export type { ActDetailRestricted };
export function useRequests(actId: string | undefined) {
  const c = useClient();
  const { viewMode } = useChannelScope();
  return useQuery({
    queryKey: qk.requests(actId ?? ""),
    queryFn: () => c.GET<Event[]>(`/acts/${String(actId)}/requests`),
    enabled: Boolean(actId) && viewMode.kind === "author",
  });
}
export function useConflicts(channelId: string) {
  const c = useClient();
  return useQuery({
    queryKey: qk.conflicts(channelId),
    queryFn: () => c.GET<Conflict[]>(`/channels/${channelId}/conflicts`, { query: { status: "open" } }),
  });
}
export function useCompare(channelId: string, a: string, b: string) {
  const c = useClient();
  return useQuery({
    queryKey: qk.compare(channelId, a, b),
    queryFn: () => c.GET<Comparison>(`/channels/${channelId}/compare`, { query: { a, b } }),
    enabled: Boolean(a && b && a !== b),
  });
}
export function useDiagnostics(channelId: string, branch: string | undefined) {
  const c = useClient();
  return useQuery({
    queryKey: qk.diagnostics(channelId, branch ?? ""),
    queryFn: () => c.GET<Diagnostics>(`/channels/${channelId}/diagnostics`, { query: { branch } }),
    enabled: Boolean(branch),
  });
}
export function useChannelUsage(channelId: string, enabled: boolean, actId?: string) {
  const c = useClient();
  return useQuery({
    queryKey: actId ? [...qk.usage(channelId), actId] : qk.usage(channelId),
    queryFn: () => c.GET<UsageAggregate>(`/channels/${channelId}/usage`, { query: { act: actId } }),
    enabled,
  });
}
/** 由实时推送写入的本地状态 */
export function useAwaiting() {
  const { channelId, asSeat } = useChannelScope();
  return useQuery<AwaitingState | null>({ queryKey: qk.awaiting(channelId, asSeat), queryFn: () => null, staleTime: Infinity, gcTime: Infinity });
}
export function useRunProgress() {
  const { channelId, asSeat } = useChannelScope();
  return useQuery<RunProgressState | null>({ queryKey: qk.runProgress(channelId, asSeat), queryFn: () => null, staleTime: Infinity, gcTime: Infinity });
}

/** 模型正在写的稿纸块（block.draft 派生）：已经写出的全文。 */
export function useLiveBlocks() {
  const { channelId, asSeat } = useChannelScope();
  return useQuery<LiveBlockState[]>({ queryKey: qk.liveBlocks(channelId, asSeat), queryFn: () => [], staleTime: Infinity, gcTime: Infinity });
}

export function useAnnotations(channelId: string, enabled: boolean) {
  const c = useClient();
  return useQuery({
    queryKey: qk.annotations(channelId),
    queryFn: () => c.GET<Annotation[]>(`/channels/${channelId}/annotations`, { query: { status: "open" } }),
    enabled,
  });
}
export function useSlots(actId: string | null | undefined) {
  const c = useClient();
  const { channelId, asSeat } = useChannelScope();
  return useQuery({
    queryKey: ["slots", channelId, actId ?? "", asSeat],
    queryFn: () => c.GET<SlotView>(`/channels/${channelId}/slots`, { query: { act: actId ?? undefined } }),
  });
}

export function useEventGraph(branch: string, params: EventGraphParams, enabled = true) {
  const c = useClient();
  const { channelId, asSeat } = useChannelScope();
  return useQuery({
    queryKey: qk.eventGraph(channelId, branch, asSeat, params),
    queryFn: ({ signal }) => c.GET<EventGraphView>(`/channels/${channelId}/event-graph`, { query: { branch, ...params }, signal }),
    enabled,
  });
}
