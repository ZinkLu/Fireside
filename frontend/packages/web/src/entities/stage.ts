// 舞台的"当前线 / 当前幕"推导：作者视图读 timeline；角色视图读 screen 的最后一幕。
import type { Seat } from "@fireside/api-client";
import { useSearchParams } from "react-router";
import { useChannel, useScreen, useSeats, useTimeline } from "./channel";
import { useEntities } from "./world";
import { useChannelScope } from "../shared/view/channelScope";

export function useStageModel() {
  const { viewMode } = useChannelScope();
  const [params] = useSearchParams();
  const isAuthor = viewMode.kind === "author";
  const timeline = useTimeline();
  const tl = timeline.data;
  const branchParam = params.get("branch") ?? undefined;
  const validParam = branchParam && (!tl || tl.branches.some((b) => b.id === branchParam)) ? branchParam : undefined;
  const authorBranch = isAuthor ? validParam ?? tl?.canon_branch_id : branchParam;
  const screen = useScreen(authorBranch, !isAuthor || Boolean(tl));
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
