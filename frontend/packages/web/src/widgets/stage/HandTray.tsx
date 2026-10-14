import { useQuery } from "@tanstack/react-query";
import type { AnyActDetail, Seat, SubChannel } from "@fireside/api-client";
import { Button, Drawer, Field, MultiCheck, TextArea } from "@fireside/ui";
import { useState } from "react";
import { SubChannelItem } from "./SubChannelControls";
import { useMediaUrl } from "../../shared/api/useMediaUrl";
import { useAwaiting, useRunProgress } from "../../entities/channel";
import { useRunMutations } from "../../features/actActions";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";
import { useChannelScope } from "../../shared/view/channelScope";

/** 角色视图的出手托盘。 */
export function HandTray({ detail, seats, nameOf, embedded = false }: { detail: AnyActDetail | undefined; seats: Seat[]; nameOf: (s: Seat | undefined) => string; embedded?: boolean }) {
  const c = useClient();
  const { viewMode } = useChannelScope();
  const awaiting = useAwaiting().data;
  const progress = useRunProgress().data;
  const [privateOpen, setPrivateOpen] = useState(false);
  const [speech, setSpeech] = useState("");
  const [action, setAction] = useState("");
  const [withSeats, setWithSeats] = useState<string[]>([]);
  const actId = detail?.act.id ?? "";
  const r = useRunMutations(actId);
  const request = useAction(() => c.POST(`/acts/${actId}/requests`, { body: { kind: "private", with_seat_ids: withSeats } }), {
    successText: "已向驱动席申请",
    onSuccess: () => { setWithSeats([]); },
  });
  const privateChannels = useQuery({ queryKey: ["subChannels", actId, c.options.asSeat ?? "author"], queryFn: () => c.GET<SubChannel[]>(`/acts/${actId}/sub-channels`), enabled: Boolean(actId) && viewMode.kind === "seat" });
  const ownSeat = seats.find((item) => viewMode.kind === "seat" && item.id === viewMode.seatId);
  const portrait = useMediaUrl(ownSeat?.entity?.avatar_ref ? `/media/${ownSeat.entity.avatar_ref}/content` : null);
  if (viewMode.kind !== "seat") return null;
  const mySeat = viewMode.seatId;
  const activeRun = detail?.runs.find((x) => ["queued", "running", "awaiting_human"].includes(x.status));
  const restrictedAwaiting = detail && "awaiting" in detail ? detail.awaiting?.seat_id : undefined;
  const currentAwaiting = activeRun && awaiting?.runId === activeRun.id ? awaiting : null;
  const myTurn = detail?.act.status === "draft" && Boolean(activeRun) && (currentAwaiting?.seatId === mySeat || restrictedAwaiting === mySeat || activeRun?.awaiting?.seat_id === mySeat);
  const runId = activeRun?.id;
  const seat = seats.find((item) => item.id === mySeat);
  const name = seat ? nameOf(seat) : viewMode.displayName;
  const progressName = progress?.runId === activeRun?.id && progress ? nameOf(seats.find((s) => s.id === progress.seatId)) : undefined;
  const privateItems = privateChannels.data?.filter(sc => sc.status === "open" && sc.kind === "private") ?? [];
  return (
    <section className="hand-tray" aria-label={embedded ? undefined : "出手"}>
      <div className="hand-identity">{portrait.url ? <img src={portrait.url} alt={`${name}的画像`} width={32} height={32} /> : null}<h3>{name}</h3><Button onClick={() => { setPrivateOpen(true); }}>私下对话 {privateItems.length}</Button></div>
      <div className="script-live-status" aria-live="assertive" aria-atomic="true">{myTurn ? `轮到${name}出手` : ""}</div>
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
      <Drawer open={privateOpen} onClose={() => { setPrivateOpen(false); }} title="私下对话">
      {privateChannels.isError ? <p role="alert">私下对话加载失败。<Button onClick={() => { void privateChannels.refetch(); }}>重试</Button></p> : null}
      {privateItems.map(sc => <section key={sc.id}><h3>{sc.member_seat_ids.map(id => nameOf(seats.find(item => item.id === id))).join("、")}</h3><SubChannelItem id={sc.id} actId={actId} seatName={id => nameOf(seats.find(item => item.id === id))} manage={false} canMessage={sc.can_message !== false} /></section>)}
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
      </Drawer>
    </section>
  );
}
