// 舞台的"当前线 / 当前幕"推导：作者视图读 timeline；角色视图读 screen 的最后一幕。
import type { Seat, TimelineView } from "@fireside/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useSearchParams } from "react-router";
import { useChannel, useScreen, useSeats, useTimeline } from "./channel";
import { useEntities } from "./world";
import { useChannelScope } from "../shared/view/channelScope";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { refreshTimelineCache } from "./timelineRefresh";

export function useStageModel() {
  const { viewMode, channelId } = useChannelScope();
  const client = useClient();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const isAuthor = viewMode.kind === "author";
  const timeline = useTimeline();
  const tl = timeline.data;
  const branchParam = params.get("branch") ?? undefined;
  const authorBranch = isAuthor ? branchParam ?? tl?.canon_branch_id : branchParam;
  const knownBranch = tl?.branches.some((branch) => branch.id === authorBranch) === true;
  useEffect(() => {
    if (!isAuthor || !branchParam || !tl || knownBranch) return;
    let active = true;
    // Cached absence is not evidence of an invalid URL: a just-created branch
    // or an external write may not be present in this snapshot yet.
    void refreshTimelineCache(qc, qk.timeline(channelId), (signal) => client.GET<TimelineView>(`/channels/${channelId}/timeline`, { signal })).then((fresh) => {
      if (!active || fresh.branches.some((branch) => branch.id === branchParam)) return;
      const next = new URLSearchParams(params); next.set("branch", fresh.canon_branch_id); next.delete("act"); setParams(next, { replace: true });
    }).catch(() => { /* The timeline query exposes failure and retry; keep the requested URL. */ });
    return () => { active = false; };
  }, [isAuthor, branchParam, knownBranch, tl, params, setParams, qc, channelId, client]);
  const screen = useScreen(authorBranch, !isAuthor || knownBranch, isAuthor ? params.get("act") ?? undefined : undefined);
  // 角色视图没有版本线：以稿纸回报的 branch_id 为准
  const branchId = authorBranch ?? screen.data?.branch_id;
  const branch = tl?.branches.find((b) => b.id === branchId);
  const lastScreenAct = screen.data?.acts.at(-1)?.act;
  const actParam = params.get("act");
  const currentActId = isAuthor
    ? (actParam && tl?.acts.some((a) => a.id === actParam) ? actParam : null) ?? branch?.draft_act_id ?? branch?.tip_act_id ?? null
    : lastScreenAct?.id ?? null;
  const draftActId = isAuthor ? branch?.draft_act_id ?? null : lastScreenAct?.status === "draft" ? lastScreenAct.id : null;
  return { isAuthor, timeline, branchId, branch, screen, currentActId, draftActId };
}

/** 席位显示名：实体名或"驱动席"。 */
export function useSeatNames(channelId: string) {
  const seats = useSeats().data ?? [];
  const channel = useChannel(channelId).data;
  const entities = useEntities(channel?.world_id).data ?? [];
  const byEnt = new Map(entities.map((e) => [e.id, e.name]));
  const nameOf = (s: Seat | undefined) =>
    !s ? "某人" : s.role === "driver" ? (channel?.permissions.driver_label ?? "") || "驱动席" : s.entity?.name ?? byEnt.get(s.entity_id ?? "") ?? "某人";
  const map = new Map(seats.map((s) => [s.id, nameOf(s)]));
  return { seats, nameOf, seatName: (id: string) => map.get(id) ?? "某人" };
}
