import type { ActDetail, AdoptResult, ConflictChoice, FactCandidate, RedraftResult } from "@fireside/api-client";
import { actDepthLabel, terms } from "@fireside/domain";
import { Badge, Button, Dialog, List } from "@fireside/ui";
import type { QueryKey } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { useConflicts } from "../../entities/channel";
import { useActKeys, useActMutations } from "../../features/actActions";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";
import { useChannelScope } from "../../shared/view/channelScope";
import { actBlockerReason } from "./actBlockerReason";

const STATUS = { achieved: "已达成", partial: "部分达成", missed: "未达成" } as const;
const CHOICES: { value: ConflictChoice; label: string }[] = [
  { value: "keep_existing", label: "保留既有设定" },
  { value: "take_new", label: "采用本幕设定" },
  { value: "both_as_claim", label: "两种说法均保留为陈述" },
  { value: "both_hold", label: "两者都成立" },
];

function CandidateRow({ cand, actKeys }: { cand: FactCandidate; actKeys: QueryKey[] }) {
  const c = useClient();
  const adopt = useAction((layer: "world" | "channel") => c.POST<AdoptResult>(`/candidates/${cand.id}/adopt`, { body: { layer } }), {
    invalidate: actKeys,
    successText: (r) => (r.draft_opened ? "已采纳；已开一幕整理草稿，定稿即生效" : "已采纳"),
  });
  const discard = useAction(() => c.POST(`/candidates/${cand.id}/discard`), { invalidate: actKeys });
  const status = { pending: "", adopted: "（已采纳）", discarded: "（未采纳）", conflicted: "（有冲突，待处理）" }[cand.status];
  const busy = adopt.isPending || discard.isPending;
  return (
    <div className="summary-candidate">
      <Badge>{cand.default_layer === "world" ? "世界设定" : "剧本设定"}</Badge> {cand.statement} {status}
      {cand.gate1_reason ? <div><small>采纳理由：{cand.gate1_reason}</small></div> : null}
      {cand.status === "pending" || cand.status === "adopted" ? (
        <div>
          <Button loading={adopt.isPending && adopt.variables === "world"} disabled={busy} onClick={() => { adopt.mutate("world"); }}>{terms.promote}</Button>{" "}
          <Button loading={adopt.isPending && adopt.variables === "channel"} disabled={busy} onClick={() => { adopt.mutate("channel"); }}>仅用于本剧本</Button>{" "}
          <Button loading={discard.isPending} disabled={busy} onClick={() => { discard.mutate(); }}>不采纳</Button>
        </div>
      ) : null}
    </div>
  );
}

export function SummaryOverlay({ detail, open, onClose }: { detail: ActDetail; open: boolean; onClose: () => void }) {
  const c = useClient();
  const nav = useNavigate();
  const { channelId } = useChannelScope();
  const actId = detail.act.id;
  const keys = useActKeys(actId);
  const m = useActMutations(actId);
  const summary = detail.record.summary;
  const channelConflicts = (useConflicts(channelId).data ?? []).filter((x) => x.act_id === actId);
  const conflicts = channelConflicts.length ? channelConflicts : detail.conflicts;
  const keepThread = useAction(
    (v: { text: string; event_ids: string[] }) => c.POST(`/acts/${actId}/annotations`, { body: { kind: "thread", text: v.text, refs: { event_ids: v.event_ids, fact_ids: [] } } }),
    { invalidate: [["annotations", channelId]], successText: "已记为伏笔" },
  );
  const resolve = useAction((v: { id: string; choice: ConflictChoice }) => c.POST(`/conflicts/${v.id}/resolve`, { body: { choice: v.choice } }), { invalidate: keys });
  const branchOff = useAction(
    async () => {
      await c.POST(`/acts/${actId}/commit`);
      return c.POST<RedraftResult>(`/acts/${actId}/redraft`, { body: {} });
    },
    { invalidate: keys, onSuccess: (r) => { onClose(); void nav(`/channels/${channelId}?branch=${r.branch.id}`); } },
  );
  const commitReason = actBlockerReason(detail, "commit");
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`${actDepthLabel(detail.act.depth)} · 总结`}
      footer={
        <>
          <Button loading={branchOff.isPending} disabledReason={commitReason} onClick={() => { branchOff.mutate(); }}>{terms.branchFrom}</Button>{" "}
          <Button className="button-primary" loading={m.commit.isPending} disabledReason={commitReason} onClick={() => { m.commit.mutate(undefined, { onSuccess: onClose }); }}>{terms.commit}</Button>
        </>
      }
    >
      {!summary ? (
        <p>总结尚未生成。</p>
      ) : (
        <>
          <h3>{terms.summary.achievement}</h3>
          <List items={summary.achievement} empty="暂无目标达成记录" itemKey={(a) => a.goal} render={(a) => <><Badge>{STATUS[a.status]}</Badge> {a.goal}</>} />
          <h3>{terms.summary.deviations}</h3>
          <List
            items={summary.deviations}
            itemKey={(d) => d.text}
            empty="没有偏离"
            render={(d) => (
              <>
                {d.text}{"\u3000"}<small>{d.kind === "within_direction" ? "方向内偏离" : "方向外偏离"}</small>{" "}
                <Button loading={keepThread.isPending && keepThread.variables.text === d.text} onClick={() => { keepThread.mutate({ text: d.text, event_ids: d.evidence_event_ids }); }}>记为{terms.thread}</Button>{" "}
                <Button loading={m.redo.isPending} disabledReason={actBlockerReason(detail, "redo")} onClick={() => { m.redo.mutate(undefined, { onSuccess: onClose }); }}>重推这一幕</Button>
              </>
            )}
          />
        </>
      )}
      <h3>{terms.summary.candidates}</h3>
      <List items={detail.candidates} itemKey={(x) => x.id} empty="暂无候选设定" render={(x) => <CandidateRow cand={x} actKeys={keys} />} />
      <h3>{terms.conflict}</h3>
      <List
        items={conflicts.filter((x) => x.status === "open")}
        itemKey={(x) => x.id}
        empty="没有冲突"
        render={(x) => (
          <div>
            <div>既有：{x.existing_fact?.statement ?? "（既有设定）"}{x.existing_born_depth ? `（${actDepthLabel(x.existing_born_depth)}）` : ""}</div>
            <div>本幕：{x.candidate?.statement ?? detail.candidates.find((k) => k.id === x.candidate_id)?.statement ?? "（新说法）"}</div>
            {x.note ? <small>{x.note}</small> : null}
            <div>
              {CHOICES.filter((ch) => ch.value !== "both_hold" || x.kind === "semantic").map((ch) => (
                <Button key={ch.value} loading={resolve.isPending && resolve.variables.id === x.id && resolve.variables.choice === ch.value} disabled={resolve.isPending && resolve.variables.id === x.id} onClick={() => { resolve.mutate({ id: x.id, choice: ch.value }); }}>
                  {ch.label}
                </Button>
              ))}
            </div>
          </div>
        )}
      />
    </Dialog>
  );
}
