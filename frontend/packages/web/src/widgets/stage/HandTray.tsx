import type { AnyActDetail, Seat } from "@fireside/api-client";
import { Button, Field, MultiCheck, TextArea } from "@fireside/ui";
import { useState } from "react";
import { useAwaiting, useRunProgress } from "../../entities/channel";
import { useRunMutations } from "../../features/actActions";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";
import { useChannelScope } from "../../shared/view/channelScope";

/** 角色视图的出手托盘。 */
export function HandTray({ detail, seats, nameOf }: { detail: AnyActDetail | undefined; seats: Seat[]; nameOf: (s: Seat | undefined) => string }) {
  const c = useClient();
  const { viewMode } = useChannelScope();
  const awaiting = useAwaiting().data;
  const progress = useRunProgress().data;
  const [speech, setSpeech] = useState("");
  const [action, setAction] = useState("");
  const [withSeats, setWithSeats] = useState<string[]>([]);
  const actId = detail?.act.id ?? "";
  const r = useRunMutations(actId);
  const request = useAction(() => c.POST(`/acts/${actId}/requests`, { body: { kind: "private", with_seat_ids: withSeats } }), {
    successText: "已向驱动席申请",
    onSuccess: () => { setWithSeats([]); },
  });
  if (viewMode.kind !== "seat") return null;
  const mySeat = viewMode.seatId;
  const activeRun = detail?.runs.find((x) => ["queued", "running", "awaiting_human"].includes(x.status));
  const restrictedAwaiting = detail && "awaiting" in detail ? detail.awaiting?.seat_id : undefined;
  const currentAwaiting = activeRun && awaiting?.runId === activeRun.id ? awaiting : null;
  const myTurn = detail?.act.status === "draft" && Boolean(activeRun) && (currentAwaiting?.seatId === mySeat || restrictedAwaiting === mySeat || activeRun?.awaiting?.seat_id === mySeat);
  const runId = activeRun?.id;
  const seat = seats.find((item) => item.id === mySeat);
  const name = seat ? nameOf(seat) : viewMode.displayName;
  const progressName = progress ? nameOf(seats.find((s) => s.id === progress.seatId)) : undefined;
  return (
    <section className="hand-tray" aria-label="出手">
      <h3>{name} · 当前席位</h3>
      {!detail ? <p>尚未开幕，等待作者创建下一幕。</p> : detail.act.status === "committed" ? <p>本幕已定稿，等待驱动席开幕。</p> : !activeRun && !myTurn ? <p>{detail.runs.length ? "本轮已结束，等待驱动席继续推演或生成总结。" : "本幕尚未开始推演。"}</p> : null}
      {activeRun && !myTurn ? <p>{progressName ? `${progressName}在出手…` : "等待其他角色完成回合…"}</p> : null}
      {myTurn && runId ? (
        <div>
          <h4>轮到你</h4>
          <p><small>提交的台词和动作会写入本幕，后续角色将据此回应。</small></p>
          <Field label="台词"><TextArea value={speech} onChange={setSpeech} /></Field>
          <Field label="动作"><TextArea value={action} onChange={setAction} /></Field>
          <Button
            className="button-primary"
            disabled={!speech.trim() && !action.trim()}
            loading={r.humanTurn.isPending}
            onClick={() => { r.humanTurn.mutate(
                { runId, seatId: mySeat, speech, action },
                { onSuccess: () => { setSpeech(""); setAction(""); } },
              ); }
            }
          >
            出手
          </Button>
        </div>
      ) : null}
      {detail?.act.status === "draft" ? (
        <fieldset>
          <legend>申请私下对话</legend>
          <MultiCheck
            options={seats.filter((s) => s.role === "character" && s.id !== mySeat).map((s) => ({ value: s.id, label: nameOf(s) }))}
            value={withSeats}
            onChange={setWithSeats}
          />
          <Button disabled={withSeats.length === 0} loading={request.isPending} onClick={() => { request.mutate(); }}>申请</Button>
        </fieldset>
      ) : null}
    </section>
  );
}
