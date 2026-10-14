import type { Event, Seat } from "@fireside/api-client";
import { canSee, terms } from "@fireside/domain";
import { Button, Drawer, Menu, type MenuItem } from "@fireside/ui";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { useSeats } from "../../entities/channel";
import { useSwitchView } from "../../features/switchView";
import { useSetOccupant } from "../../features/takeSeat";
import { storySettingsPath } from "../../shared/modules";
import { useChannelScope } from "../../shared/view/channelScope";
import { TraceList } from "../agentTraces/AgentTraceViews";

interface CharacterInspectorProps {
  actId: string | null;
  events: Event[];
  seats: Seat[];
  selectedSeatId: string | null;
  presentSeatIds?: string[];
  nameOf: (seat: Seat) => string;
  seatName: (id: string) => string;
  onSelectSeat: (id: string) => void;
}

/** Inspect only the events already returned for this viewer and this act. */
export function CharacterInspector({ actId, events, seats, selectedSeatId, presentSeatIds, nameOf, seatName, onSelectSeat }: CharacterInspectorProps) {
  const { channelId, viewMode } = useChannelScope();
  const seatsQuery = useSeats();
  const { enter, entering, busy } = useSwitchView(channelId);
  const navigate = useNavigate();
  const setOcc = useSetOccupant(channelId);
  const [tracesOpen, setTracesOpen] = useState(false);
  const characters = seats.filter((seat) => seat.role === "character");
  const selected = characters.find((seat) => seat.id === selectedSeatId)
    ?? characters.find((seat) => viewMode.kind === "seat" && seat.id === viewMode.seatId)
    ?? characters.at(0);
  const canInspect = canSee(viewMode, "agents");
  const canSwitch = canSee(viewMode, "seatSwitch");
  const thoughts = events.filter((event) => event.kind === "inner_monologue"
    && "seat_id" in event.author && event.author.seat_id === selected?.id);

  const actions: MenuItem[] = selected ? [
    ...(canInspect && actId ? [{ key: "traces", label: "调用记录", onSelect: () => { setTracesOpen(true); } }] : []),
    ...(canSwitch ? [
      { key: "take", label: terms.takeSeat, disabled: busy || entering === selected.id, onSelect: () => { void enter(selected, nameOf(selected)); } },
      ...(selected.occupant.kind !== "agent" ? [{ key: "agent", label: "交给 AI 演绎", disabled: setOcc.isPending, onSelect: () => { setOcc.mutate({ seatId: selected.id, occupant: { kind: "agent" } }); } }] : []),
      { key: "cast", label: "管理席位", onSelect: () => { void navigate(storySettingsPath(channelId, "cast")); } },
      { key: "theatre", label: `进入${terms.theatre}`, onSelect: () => { void navigate(`/theatre/${channelId}`); } },
    ] : []),
  ] : [];
  if (seatsQuery.isError) return <p role="alert">角色席位加载失败。<Button onClick={() => { void seatsQuery.refetch(); }}>重试</Button></p>;
  if (seatsQuery.isPending) return <p className="creative-muted" role="status">正在加载角色席位…</p>;

  return <section className="character-inspector" aria-label="人物检查">

    <div className="character-picker" aria-label="选择查看的人物">
      {characters.map((seat) => <Button key={seat.id} className="character-choice" aria-pressed={selected?.id === seat.id} onClick={() => { onSelectSeat(seat.id); }}>
        <span className="character-initial" aria-hidden="true">{nameOf(seat).slice(0, 1)}</span>
        <span className="character-choice-name">{nameOf(seat)}</span>
        {presentSeatIds ? <span className={`character-presence${presentSeatIds.includes(seat.id) ? " is-present" : ""}`}>{presentSeatIds.includes(seat.id) ? "在场" : "不在场"}</span> : null}
      </Button>)}
    </div>
    {selected ? <>
      <div className="character-profile">
        <div className="section-heading"><h3>{nameOf(selected)}</h3>{actions.length ? <Menu label="人物操作" items={actions} /> : null}</div><small>{selected.occupant.kind === "agent" ? "AI 演绎" : selected.occupant.kind === "human" ? "真人演绎" : terms.emptySeat}</small>
        {selected.entity?.summary ? <p>{selected.entity.summary}</p> : null}
        {viewMode.kind === "seat" && selected.entity_id ? <Link to={`/channels/${channelId}/world?${new URLSearchParams({ tab: "entities", entity: selected.entity_id })}`}>查看档案</Link> : null}
      </div>
      <section className="character-thoughts" aria-label="本幕内心独白">
        <div className="section-heading"><h3>{terms.eventKind.inner_monologue}</h3><small>本幕</small></div>
        {thoughts.length ? <ol>{thoughts.map((event) => <li key={event.id}>
          <p>{event.content.text}</p>
          {events.length <= 200 && !event.sub_channel_id ? <a href={`#event-${event.id}`} aria-label={`定位第 ${String(event.seq)} 条内心独白`}>第 {event.seq} 条记录</a> : <small>第 {event.seq} 条记录</small>}
        </li>)}</ol> : <p className="character-empty">{viewMode.kind === "seat" && selected.id !== viewMode.seatId ? "当前视角无法查看这位人物的内心独白。" : "本幕还没有这位人物的内心独白。"}</p>}
      </section>
      {canInspect && actId ? <Drawer open={tracesOpen} onClose={() => { setTracesOpen(false); }} title={`${nameOf(selected)} · 本幕调用记录`}>
        {tracesOpen ? <TraceList key={`${actId}:${selected.id}`} channelId={channelId} seatName={seatName} filters={{ actId, seatId: selected.id }} heading="本幕调用记录" /> : null}
      </Drawer> : null}
    </> : <p className="creative-muted">暂无角色席位。{canSwitch ? <Link to={storySettingsPath(channelId, "cast")}>添加席位</Link> : null}</p>}
  </section>;
}
