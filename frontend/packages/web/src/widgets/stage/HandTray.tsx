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
  const myTurn = awaiting?.seatId === mySeat || restrictedAwaiting === mySeat || activeRun?.awaiting?.seat_id === mySeat;
  const runId = (awaiting?.runId ?? "") || activeRun?.id;
  const name = viewMode.displayName;
  const progressName = progress ? nameOf(seats.find((s) => s.id === progress.seatId)) : undefined;
  return (
    <section aria-label="出手">
      <h3>{name} · 你在演</h3>
      {detail?.act.status !== "draft" || (!activeRun && !myTurn) ? <p>这一幕还没开演——等驱动席开演。</p> : null}
      {activeRun && !myTurn ? <p>{progressName ? `${progressName}在出手…` : "还没轮到你"}</p> : null}
      {myTurn && runId ? (
        <div>
          <h4>轮到你</h4>
          <p><small>你说的话会写进这一幕，别人的 Agent 接着你演。你只知道{name}知道的。</small></p>
          <Field label="说"><TextArea value={speech} onChange={setSpeech} /></Field>
          <Field label="做"><TextArea value={action} onChange={setAction} /></Field>
          <Button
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
          <legend>向主持人申请私下说</legend>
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
