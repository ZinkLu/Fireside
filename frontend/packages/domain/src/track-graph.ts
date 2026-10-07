import { foldTrackNodes } from "./trackFold";
import type { ActId, Branch, BranchId, TimelineAct, TimelineView } from "@fireside/api-client";
import { actDepthLabel } from "./text";

export type LineStyle = "ink" | "indigo" | "dashed";

export interface TrackActNode {
  id: ActId;
  act: TimelineAct;
  col: number;
  row: number;
  depthLabel: string;
  isCanon: boolean;
  isDraft: boolean;
  isTip: boolean;
  isFork: boolean;
  isKeyAct: boolean;
  lineStyle: LineStyle;
  fold?: { ids: string[]; expanded: boolean };
}
export interface TrackGraphLayout {
  nodes: TrackActNode[];
  edges: { from: ActId; to: ActId; isForkEdge: boolean }[];
  columns: { col: number; branchId: BranchId; name: string; lineStyle: LineStyle; isCanon: boolean }[];
  columnCount: number;
  rowCount: number;
  warnings: string[];
}

export function lineStyleOf(branch: Branch, canonBranchId: BranchId): LineStyle {
  if (branch.id === canonBranchId) return "ink";
  return branch.status === "abandoned" ? "dashed" : "indigo";
}

/** 正传血统占 0 列，其余分支贪心分列；折叠连续过场并保留展开/定位的幕。 */
export function layoutTrackGraph(timeline: TimelineView, expanded: ReadonlySet<ActId> = new Set(), focusActId?: ActId): TrackGraphLayout {
  const warnings: string[] = [];
  const acts = timeline.acts.filter((a) => a.status !== "discarded");
  const byId = new Map(acts.map((a) => [a.id, a]));
  const children = new Map<ActId, ActId[]>();
  for (const a of acts) {
    if (a.parent_act_id && !byId.has(a.parent_act_id)) warnings.push(`orphan ${a.id}`);
    if (a.parent_act_id && byId.has(a.parent_act_id)) {
      const list = children.get(a.parent_act_id) ?? [];
      list.push(a.id);
      children.set(a.parent_act_id, list);
    }
  }
  // 以父链重算 depth
  const depth = new Map<ActId, number>();
  const depthOf = (id: ActId, guard = 0): number => {
    const cached = depth.get(id);
    if (cached !== undefined) return cached;
    const a = byId.get(id);
    const p = a?.parent_act_id;
    const d = p && byId.has(p) && guard < 10_000 ? depthOf(p, guard + 1) + 1 : 1;
    depth.set(id, d);
    return d;
  };
  acts.forEach((a) => depthOf(a.id));

  const branches = new Map(timeline.branches.map((b) => [b.id, b]));
  const canon = branches.get(timeline.canon_branch_id);
  const canonSet = new Set<ActId>();
  let cur = canon?.draft_act_id ?? canon?.tip_act_id ?? null;
  while (cur && !canonSet.has(cur)) {
    const curAct = byId.get(cur);
    if (!curAct) break;
    canonSet.add(cur);
    cur = curAct.parent_act_id ?? null;
  }

  const colOf = new Map<ActId, number>();
  canonSet.forEach((id) => colOf.set(id, 0));
  const columns: TrackGraphLayout["columns"] = [];
  if (canon) columns.push({ col: 0, branchId: canon.id, name: canon.name, lineStyle: "ink", isCanon: true });

  // 其余分支
  const groups = new Map<BranchId, TimelineAct[]>();
  for (const a of acts) {
    if (canonSet.has(a.id)) continue;
    const list = groups.get(a.branch_id) ?? [];
    list.push(a);
    groups.set(a.branch_id, list);
  }
  const ranges = [...groups.entries()].map(([bid, list]) => {
    const minD = Math.min(...list.map((a) => depthOf(a.id)));
    const maxD = Math.max(...list.map((a) => depthOf(a.id)));
    return { bid, list, start: minD, end: maxD };
  });
  ranges.sort((x, y) => x.start - y.start || x.bid.localeCompare(y.bid));
  const lastRow: number[] = [canonSet.size ? Number.POSITIVE_INFINITY : -1];
  for (const r of ranges) {
    let col = lastRow.findIndex((lr, i) => i > 0 && lr < r.start - 1);
    if (col < 0) {
      col = lastRow.length;
      lastRow.push(-1);
    }
    lastRow[col] = r.end;
    r.list.forEach((a) => colOf.set(a.id, col));
    const b = branches.get(r.bid);
    columns.push({
      col,
      branchId: r.bid,
      name: b?.name ?? r.bid,
      lineStyle: b ? lineStyleOf(b, timeline.canon_branch_id) : "indigo",
      isCanon: false,
    });
  }

  const tips = new Set(timeline.branches.map((b) => b.tip_act_id).filter(Boolean) as ActId[]);
  const forkFrom = new Set(timeline.branches.map((b) => b.forked_from_act_id).filter(Boolean) as ActId[]);
  const nodes: TrackActNode[] = acts.map((a) => {
    const col = colOf.get(a.id) ?? 0;
    const b = branches.get(a.branch_id);
    const isFork = (children.get(a.id)?.length ?? 0) >= 2 || forkFrom.has(a.id);
    const lineStyle: LineStyle = col === 0 ? "ink" : b ? lineStyleOf(b, timeline.canon_branch_id) : "indigo";
    return {
      id: a.id,
      act: a,
      col,
      row: depthOf(a.id),
      depthLabel: actDepthLabel(depthOf(a.id)),
      isCanon: canonSet.has(a.id),
      isDraft: a.status === "draft",
      isTip: tips.has(a.id),
      isFork,
      isKeyAct: a.is_key_act || isFork,
      lineStyle,
    };
  });
  nodes.sort((x, y) => x.row - y.row || x.col - y.col);
  const edges = acts.flatMap((a) => {
    const parent = a.parent_act_id;
    if (!parent || !byId.has(parent)) return [];
    return [{
      from: parent,
      to: a.id,
      isForkEdge: (colOf.get(parent) ?? 0) !== (colOf.get(a.id) ?? 0),
    }];
  });
  const folded = foldTrackNodes(nodes, edges, expanded, focusActId);
  return {
    nodes: folded.nodes,
    edges: folded.edges,
    columns,
    columnCount: Math.max(0, ...nodes.map((n) => n.col + 1)),
    rowCount: folded.rowCount,
    warnings,
  };
}
