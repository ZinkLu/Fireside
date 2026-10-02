import type { ActDetail, Run, Seat } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Field, List, MultiCheck, Select, TextArea, TextInput, Toggle } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useAwaiting, useMe, useRequests, useRunProgress } from "../../entities/channel";
import { useMoney } from "../../entities/money";
import { useActMutations, useRunMutations } from "../../features/actActions";
import { useSwitchView } from "../../features/switchView";
import { useClient } from "../../shared/api/client";
import { blockerText } from "../../shared/i18n/errors";
import { useChannelScope } from "../../shared/view/channelScope";
import { TaskStatus } from "../../features/TaskStatus";
import { DialogueHint } from "./OpenActForm";
import { DirectionSuggest } from "./DirectionSuggest";
import { ReminderList } from "./ReminderList";
import { OpenSubChannelForm, SubChannelItem } from "./SubChannelControls";
import { SummaryOverlay } from "./SummaryOverlay";

const ACTIVE: Run["status"][] = ["queued", "running", "awaiting_human"];

function DirectionEditor({ detail, seats, nameOf, locked }: { detail: ActDetail; seats: Seat[]; nameOf: (s: Seat) => string; locked: boolean }) {
  const m = useActMutations(detail.act.id);
  const [text, setText] = useState(detail.record.direction.text);
  const [granularity, setGranularity] = useState(detail.record.direction.granularity);
  const [present, setPresent] = useState(detail.record.present_seat_ids);
  const dirty = text !== detail.record.direction.text || granularity !== detail.record.direction.granularity || present.join() !== detail.record.present_seat_ids.join();
  return (
    <fieldset disabled={locked}>
      <legend>{terms.direction.label}</legend>
      <Select
        aria-label="方向粒度"
        value={granularity}
        options={[{ value: "intent", label: terms.direction.intent }, { value: "scene", label: terms.direction.scene }]}
        onChange={setGranularity}
      />
      <Field label="本幕方向" hint="席位上的角色看不见方向">
        <TextArea value={text} onChange={setText} />
      </Field>
      <DialogueHint text={text} />
      {detail.record.direction.hints?.length ? <p><small>{detail.record.direction.hints.join("；")}</small></p> : null}
      <DirectionSuggest actId={detail.act.id} onPick={setText} />
      <Field label="在场">
        <MultiCheck options={seats.filter((s) => s.role === "character").map((s) => ({ value: s.id, label: nameOf(s) }))} value={present} onChange={setPresent} />
      </Field>
      <Toggle checked={detail.record.is_key_act} onChange={(v) => { m.patch.mutate({ is_key_act: v }); }} label={`标为${terms.keyAct}`} />{" "}
      {dirty ? (
        <Button loading={m.patch.isPending} onClick={() => { m.patch.mutate({ direction: { text, granularity }, present_seat_ids: present }); }}>
          保存方向
        </Button>
      ) : null}
    </fieldset>
  );
}

/** 作者视图的驱动席托盘（有草稿时）。 */
export function DriverTray({ detail, seats, nameOf, screenSubIds }: { detail: ActDetail; seats: Seat[]; nameOf: (s: Seat | undefined) => string; screenSubIds: string[] }) {
  const c = useClient();
  const { channelId } = useChannelScope();
  const actId = detail.act.id;
  const m = useActMutations(actId);
  const r = useRunMutations(actId);
  const { money, quote } = useMoney();
  const me = useMe().data;
  const { enter } = useSwitchView(channelId);
  const awaitingCache = useAwaiting().data;
  const progress = useRunProgress().data;
  const requests = useRequests(actId).data ?? [];
  const [narration, setNarration] = useState("");
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [openedSubs, setOpenedSubs] = useState<string[]>([]);
  const quoteQ = useQuery({ queryKey: ["quote", actId], queryFn: () => c.POST<ActDetail["quote"]>(`/acts/${actId}/quote`, { body: {} }), staleTime: 60_000 });
  const seatName = (id: string) => nameOf(seats.find((s) => s.id === id));

  const activeRun = detail.runs.find((x) => ACTIVE.includes(x.status));
  const awaitingSeat = activeRun?.awaiting?.seat_id ?? (awaitingCache?.runId === activeRun?.id ? awaitingCache?.seatId : undefined);
  const lastRun = detail.runs.at(-1);
  const blockers = detail.capabilities.blockers.map(blockerText).join("；");
  const driverSeat = seats.find((s) => s.role === "driver");
  const subIds = [...new Set([...screenSubIds, ...openedSubs])];
  const awaitingSeatObj = seats.find((s) => s.id === awaitingSeat);

  return (
    <section aria-label="驱动席">
      <h3>驱动席 · 你</h3>
      <ReminderList actId={actId} reminders={detail.reminders} />
      <DirectionEditor key={actId} detail={detail} seats={seats} nameOf={nameOf} locked={Boolean(activeRun)} />

      {activeRun ? (
        <div>
          <p>
            推演中{progress ? `：第${String(progress.round)}轮 · ${seatName(progress.seatId)}在出手` : "…"}{" "}
            <Button loading={r.cancel.isPending} onClick={() => { r.cancel.mutate(activeRun.id); }}>停下</Button>
          </p>
          {awaitingSeat ? (
            <p>
              轮到 {seatName(awaitingSeat)}（人）出手：
              <Button onClick={() => { r.skip.mutate({ runId: activeRun.id, seatId: awaitingSeat, mode: "skip" }); }}>跳过（这回合不说话）</Button>{" "}
              <Button onClick={() => { r.skip.mutate({ runId: activeRun.id, seatId: awaitingSeat, mode: "let_agent" }); }}>让 Agent 代演这一回合</Button>{" "}
              {awaitingSeatObj?.occupant.kind === "human" && awaitingSeatObj.occupant.principal_id === me?.principal.id ? (
                <Button onClick={() => void enter(awaitingSeatObj, nameOf(awaitingSeatObj))}>坐进席位以出手</Button>
              ) : null}
            </p>
          ) : null}
        </div>
      ) : (
        <p>
          <Button
            loading={m.run.isPending}
            disabledReason={detail.capabilities.can_run ? undefined : blockers || "现在还不能开跑"}
            cost={quote(quoteQ.data ?? detail.quote)}
            onClick={() => { m.run.mutate(); }}
          >
            继续推演
          </Button>{" "}
          {lastRun?.status === "failed" ? <small>上一次没跑成，方向还在，可以再试。</small> : null}
        </p>
      )}

      <Field label={`${terms.narrator}…`}>
        <TextInput value={narration} onChange={setNarration} />{" "}
        <Button disabled={!narration.trim()} loading={m.narrate.isPending} onClick={() => { m.narrate.mutate(narration, { onSuccess: () => { setNarration(""); } }); }}>
          写下旁白
        </Button>
      </Field>

      <OpenSubChannelForm actId={actId} seats={seats} nameOf={nameOf} driverSeatId={driverSeat?.id} onOpened={(id) => { setOpenedSubs((l) => [...l, id]); }} />
      {subIds.map((id) => (
        <SubChannelItem key={id} id={id} actId={actId} seatName={seatName} />
      ))}

      {requests.length ? (
        <div>
          <h4>想私下说几句的申请</h4>
          <List items={requests} itemKey={(e) => e.id} render={(e) => e.content.text} />
        </div>
      ) : null}

      <p>
        {detail.record.summary ? (
          <Button onClick={() => { setSummaryOpen(true); }}>本幕收笔 · 看总结</Button>
        ) : (
          <Button loading={m.summary.isPending} disabled={Boolean(activeRun)} onClick={() => { m.summary.mutate(); }}>收笔 · 写总结</Button>
        )}{" "}
        <Button loading={m.redo.isPending} disabledReason={detail.capabilities.can_redo ? undefined : blockers || "现在不能重推"} onClick={() => { m.redo.mutate(); }}>
          重推这一幕
        </Button>{" "}
        <Button loading={m.commit.isPending} disabledReason={detail.capabilities.can_commit ? undefined : blockers || "现在还不能定稿"} onClick={() => { m.commit.mutate(); }}>
          {terms.commit}
        </Button>{" "}
        <Button loading={m.discard.isPending} onClick={() => { if (window.confirm("弃掉这一幕草稿？已花的钱不会退回")) m.discard.mutate(); }}>
          弃掉这一幕
        </Button>
      </p>
      {m.summary.data ? <p><TaskStatus taskId={m.summary.data.task_id} label="总结" /></p> : null}
      {detail.record.usage ? <p><small>本幕已花 {money(detail.record.usage.cost_usd_micros)}</small></p> : null}
      {summaryOpen ? <SummaryOverlay detail={detail} open onClose={() => { setSummaryOpen(false); }} /> : null}
    </section>
  );
}
