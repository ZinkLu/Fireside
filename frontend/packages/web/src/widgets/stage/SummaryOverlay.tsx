import type { ActDetail, AdoptResult, ConflictChoice, FactCandidate, RedraftResult } from "@fireside/api-client";
import { actDepthLabel, terms } from "@fireside/domain";
import { Badge, Button, Dialog, List } from "@fireside/ui";
import type { QueryKey } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { useConflicts } from "../../entities/channel";
import { useActKeys, useActMutations } from "../../features/actActions";
import { useClient } from "../../shared/api/client";
import { blockerText } from "../../shared/i18n/errors";
import { useAction } from "../../shared/api/useAction";
import { useChannelScope } from "../../shared/view/channelScope";

const STATUS = { achieved: "達", partial: "半", missed: "未" } as const;
const CHOICES: { value: ConflictChoice; label: string }[] = [
  { value: "keep_existing", label: "留既有的" },
  { value: "take_new", label: "用本幕的" },
  { value: "both_as_claim", label: "两种说法都留着，只当他这么说过" },
  { value: "both_hold", label: "两者都成立" },
];

function CandidateRow({ cand, actKeys }: { cand: FactCandidate; actKeys: QueryKey[] }) {
  const c = useClient();
  const adopt = useAction((layer: "world" | "channel") => c.POST<AdoptResult>(`/candidates/${cand.id}/adopt`, { body: { layer } }), {
    invalidate: actKeys,
    successText: (r) => (r.draft_opened ? "已采纳；已开一幕整理草稿，定稿即生效" : "已采纳"),
  });
  const discard = useAction(() => c.POST(`/candidates/${cand.id}/discard`), { invalidate: actKeys });
  const status = { pending: "", adopted: "（已采纳）", discarded: "（只留这次的演出）", conflicted: "（相抵，待裁决）" }[cand.status];
  return (
    <div>
      <Badge>{cand.status === "conflicted" ? "抵" : cand.default_layer === "world" ? "世" : "此"}</Badge> {cand.statement} {status}
      {cand.gate1_reason ? <div><small>为什么它约束未来：{cand.gate1_reason}</small></div> : null}
      {cand.status === "pending" || cand.status === "adopted" ? (
        <div>
          <Button loading={adopt.isPending} onClick={() => { adopt.mutate("world"); }}>{terms.promote}</Button>{" "}
          <Button loading={adopt.isPending} onClick={() => { adopt.mutate("channel"); }}>{terms.layer.channel}</Button>{" "}
          <Button loading={discard.isPending} onClick={() => { discard.mutate(); }}>不要</Button>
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
    { invalidate: [["annotations", channelId]], successText: "已记成线头" },
  );
  const resolve = useAction((v: { id: string; choice: ConflictChoice }) => c.POST(`/conflicts/${v.id}/resolve`, { body: { choice: v.choice } }), { invalidate: keys });
  const branchOff = useAction(
    async () => {
      await c.POST(`/acts/${actId}/commit`);
      return c.POST<RedraftResult>(`/acts/${actId}/redraft`, { body: {} });
    },
    { invalidate: keys, onSuccess: (r) => { onClose(); void nav(`/channels/${channelId}?branch=${r.branch.id}`); } },
  );
  const commitReason = detail.capabilities.can_commit ? undefined : detail.capabilities.blockers.map(blockerText).join("；") || "现在还不能定稿";
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`${actDepthLabel(detail.act.depth)} · 总结\u3000报告偏离，不复述剧情`}
      footer={
        <>
          <p><small>定稿之后，随时可以回到这一幕换一条路——和撤销一样便宜。</small></p>
          <Button loading={branchOff.isPending} disabledReason={commitReason} onClick={() => { branchOff.mutate(); }}>{terms.branchFrom}</Button>{" "}
          <Button loading={m.commit.isPending} disabledReason={commitReason} onClick={() => { m.commit.mutate(undefined, { onSuccess: onClose }); }}>{terms.commit}</Button>
        </>
      }
    >
      {!summary ? (
        <p>总结还没写好。</p>
      ) : (
        <>
          <h3>{terms.summary.achievement}</h3>
          <List items={summary.achievement} itemKey={(a) => a.goal} render={(a) => <><Badge>{STATUS[a.status]}</Badge> {a.goal}</>} />
          <h3>{terms.summary.deviations}{"\u3000"}值得看的都在这里</h3>
          <List
            items={summary.deviations}
            itemKey={(d) => d.text}
            empty="没有偏离"
            render={(d) => (
              <>
                {d.text}{"\u3000"}<small>{d.kind === "within_direction" ? "方向内，换了走法" : "方向外，自己岔出来的"}</small>{" "}
                <Button onClick={() => { keepThread.mutate({ text: d.text, event_ids: d.evidence_event_ids }); }}>留着，记成{terms.thread}</Button>{" "}
                <Button onClick={() => { m.redo.mutate(undefined, { onSuccess: onClose }); }}>重推这一幕</Button>
              </>
            )}
          />
        </>
      )}
      <h3>{terms.summary.candidates}</h3>
      <List items={detail.candidates} itemKey={(x) => x.id} empty="没有新冒出的设定" render={(x) => <CandidateRow cand={x} actKeys={keys} />} />
      <h3>{terms.conflict}{"\u3000"}{terms.conflictPrompt}？</h3>
      <List
        items={conflicts.filter((x) => x.status === "open")}
        itemKey={(x) => x.id}
        empty="没有相抵"
        render={(x) => (
          <div>
            <div>既有：{x.existing_fact?.statement ?? "（既有设定）"}{x.existing_born_depth ? `（${actDepthLabel(x.existing_born_depth)}）` : ""}</div>
            <div>本幕：{x.candidate?.statement ?? detail.candidates.find((k) => k.id === x.candidate_id)?.statement ?? "（新说法）"}</div>
            {x.note ? <small>{x.note}</small> : null}
            <div>
              {CHOICES.filter((ch) => ch.value !== "both_hold" || x.kind === "semantic").map((ch) => (
                <Button key={ch.value} loading={resolve.isPending} onClick={() => { resolve.mutate({ id: x.id, choice: ch.value }); }}>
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
