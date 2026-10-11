import type { ActDetail, Run, Seat } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Dialog, Field, List, MultiCheck, Select, TextArea, TextInput, Toggle, Collapsible } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useAwaiting, useChannelUsage, useMe, useRequests, useRunProgress } from "../../entities/channel";
import { useMoney } from "../../entities/money";
import { useActMutations, useRunMutations } from "../../features/actActions";
import { useSwitchView } from "../../features/switchView";
import { useClient } from "../../shared/api/client";
import { useChannelScope } from "../../shared/view/channelScope";
import { TaskStatus } from "../../features/TaskStatus";
import { DialogueHint } from "./OpenActForm";
import { DirectionSuggest } from "./DirectionSuggest";
import { ReminderList } from "./ReminderList";
import { OpenSubChannelForm, SubChannelItem } from "./SubChannelControls";
import { SummaryOverlay } from "./SummaryOverlay";
import { actBlockerReason } from "./actBlockerReason";

const ACTIVE: Run["status"][] = ["queued", "running", "awaiting_human"];

function DirectionEditor({ detail, seats, nameOf, locked }: { detail: ActDetail; seats: Seat[]; nameOf: (s: Seat) => string; locked: boolean }) {
  const m = useActMutations(detail.act.id);
  const direction = detail.record.direction;
  const [text, setText] = useState(direction?.text ?? "");
  const [granularity, setGranularity] = useState(direction?.granularity ?? "intent");
  const [present, setPresent] = useState(detail.record.present_seat_ids);
  const dirty = text !== (direction?.text ?? "") || granularity !== (direction?.granularity ?? "intent") || present.join() !== detail.record.present_seat_ids.join();
  return (
    <fieldset className="direction-editor" disabled={locked}>
      <legend className="stage-sr-only">方向与在场角色</legend>
      <Select
        aria-label="方向粒度"
        value={granularity}
        options={[{ value: "intent", label: terms.direction.intent }, { value: "scene", label: terms.direction.scene }]}
        onChange={setGranularity}
      />
      <Field label="本幕方向" hint="仅作者可见">
        <TextArea value={text} onChange={setText} rows={3} />
      </Field>
      <DialogueHint text={text} />
      {direction?.hints?.length ? <p><small>{direction.hints.join("；")}</small></p> : null}
      <DirectionSuggest actId={detail.act.id} onPick={setText} />
      <Field group label="在场">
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
  const { usageCost, quote } = useMoney();
  const usage = useChannelUsage(channelId, true, actId).data;
  const me = useMe().data;
  const { enter } = useSwitchView(channelId);
  const awaitingCache = useAwaiting().data;
  const progress = useRunProgress().data;
  const requests = useRequests(actId).data ?? [];
  const [narration, setNarration] = useState("");
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [discardOpen, setDiscardOpen] = useState(false);
  const [openedSubs, setOpenedSubs] = useState<string[]>([]);
  const quoteQ = useQuery({ queryKey: ["quote", actId, detail.record.direction, detail.record.present_seat_ids, detail.record.plan], queryFn: () => c.POST<ActDetail["quote"]>(`/acts/${actId}/quote`, { body: {} }), staleTime: 60_000 });
  const seatName = (id: string) => nameOf(seats.find((s) => s.id === id));

  const activeRun = detail.runs.find((x) => ACTIVE.includes(x.status));
  const awaitingSeat = activeRun?.awaiting?.seat_id ?? (awaitingCache?.runId === activeRun?.id ? awaitingCache?.seatId : undefined);
  const currentProgress = progress?.runId === activeRun?.id ? progress : null;
  const lastRun = detail.runs.at(-1);
  const driverSeat = seats.find((s) => s.role === "driver");
  const subIds = [...new Set([...screenSubIds, ...openedSubs])];
  const awaitingSeatObj = seats.find((s) => s.id === awaitingSeat);

  const shownReminders = detail.reminders.filter((reminder) => reminder.status === "shown").length;

  return (
    <section className={`driver-tray${activeRun ? " is-running" : ""}`} aria-label="驱动席">
      <div className="section-heading"><h2>当前草稿</h2><small>本幕花费 {usageCost(usage)}</small></div>
      {activeRun ? (
        <div className="run-status" role="status">
          <p>
            <span>推演中{currentProgress ? `：第${String(currentProgress.round)}轮 · ${seatName(currentProgress.seatId)}在出手` : "…"}</span>
            <Button loading={r.cancel.isPending} onClick={() => { r.cancel.mutate(activeRun.id); }}>停止推演</Button>
          </p>
          {awaitingSeat ? (
            <p>
              <span>等待 {seatName(awaitingSeat)} 提交：</span>
              <Button loading={r.skip.isPending && r.skip.variables.mode === "skip"} disabled={r.skip.isPending} onClick={() => { r.skip.mutate({ runId: activeRun.id, seatId: awaitingSeat, mode: "skip" }); }}>跳过此回合</Button>
              <Button loading={r.skip.isPending && r.skip.variables.mode === "let_agent"} disabled={r.skip.isPending} onClick={() => { r.skip.mutate({ runId: activeRun.id, seatId: awaitingSeat, mode: "let_agent" }); }}>由 AI 代演此回合</Button>
              {awaitingSeatObj?.occupant.kind === "human" && awaitingSeatObj.occupant.principal_id === me?.principal.id ? (
                <Button onClick={() => void enter(awaitingSeatObj, nameOf(awaitingSeatObj))}>切换到该席位</Button>
              ) : null}
            </p>
          ) : null}
        </div>
      ) : null}
      <div className="composer-actions">
        {!activeRun ? <>
          <Button
            className={detail.record.summary ? undefined : "button-primary"}
            loading={m.run.isPending}
            disabledReason={actBlockerReason(detail, "run")}
            cost={quote(quoteQ.data ?? detail.quote)}
            onClick={() => { m.run.mutate(); }}
          >
            继续推演
          </Button>
          {lastRun?.status === "failed" ? <small>上次推演失败，可以重试。</small> : null}
        </> : null}
        {detail.record.summary
          ? <Button onClick={() => { setSummaryOpen(true); }}>查看总结</Button>
          : <Button loading={m.summary.isPending} disabled={Boolean(activeRun)} onClick={() => { m.summary.mutate(); }}>生成总结</Button>}
        <Button className={detail.record.summary ? "button-primary" : undefined} loading={m.commit.isPending} disabledReason={actBlockerReason(detail, "commit")} onClick={() => { m.commit.mutate(); }}>{terms.commit}</Button>
      </div>
      {m.summary.data ? <p><TaskStatus taskId={m.summary.data.task_id} label="总结" /></p> : null}
      <Collapsible
        className="driver-tools"
        defaultOpen={window.matchMedia("(min-width: 1200px)").matches}
        summary={<><span>方向与工具</span>{shownReminders ? <small>{shownReminders} 条提醒</small> : null}{requests.length ? <small>{requests.length} 条对话申请</small> : null}</>}
      >
        {detail.record.direction?.text ? <p className="stage-direction-preview">{detail.record.direction.text}</p> : null}
        <ReminderList actId={actId} reminders={detail.reminders} />
        <Collapsible className="composer-tools" summary={<><span>调整方向与在场角色</span><small>{detail.record.present_seat_ids.length} 位在场</small></>}>
          <DirectionEditor key={actId} detail={detail} seats={seats} nameOf={nameOf} locked={Boolean(activeRun)} />
        </Collapsible>
        <Collapsible className="composer-tools" summary={<><span>旁白与私下对话</span>{subIds.length ? <small>{subIds.length} 段对话</small> : null}</>}>
          <Field label={terms.narrator}><TextInput value={narration} onChange={setNarration} /></Field>
          <Button disabled={!narration.trim()} loading={m.narrate.isPending} onClick={() => { m.narrate.mutate(narration, { onSuccess: () => { setNarration(""); } }); }}>写下旁白</Button>
          <OpenSubChannelForm actId={actId} seats={seats} nameOf={nameOf} driverSeatId={driverSeat?.id} onOpened={(id) => { setOpenedSubs((l) => [...l, id]); }} />
          {subIds.map((id) => <SubChannelItem key={id} id={id} actId={actId} seatName={seatName} />)}
        </Collapsible>
        {requests.length ? (
          <div>
            <h4>私下对话申请</h4>
            <List items={requests} itemKey={(e) => e.id} render={(e) => e.content.text} />
          </div>
        ) : null}
        <Collapsible className="composer-tools" summary="重推或弃掉草稿">
          <div className="composer-actions">
            <Button loading={m.redo.isPending} disabledReason={actBlockerReason(detail, "redo")} onClick={() => { m.redo.mutate(); }}>重推这一幕</Button>
            <Button className="button-danger" loading={m.discard.isPending} onClick={() => { setDiscardOpen(true); }}>弃掉这一幕</Button>
          </div>
        </Collapsible>
      </Collapsible>
      {summaryOpen ? <SummaryOverlay detail={detail} open onClose={() => { setSummaryOpen(false); }} /> : null}
      <Dialog open={discardOpen} onClose={() => { setDiscardOpen(false); }} title="弃掉这一幕草稿？" footer={<>
        <Button onClick={() => { setDiscardOpen(false); }}>取消</Button>
        <Button className="button-danger" loading={m.discard.isPending} onClick={() => { m.discard.mutate(undefined, { onSuccess: () => { setDiscardOpen(false); } }); }}>弃掉草稿</Button>
      </>}>
        <p>这一幕不会写进故事线。之前定稿的幕会保留，已经产生的推演花费不会退回。</p>
      </Dialog>
    </section>
  );
}
