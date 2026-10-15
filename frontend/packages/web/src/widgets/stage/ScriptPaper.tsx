import type { Event, ScreenView } from "@fireside/api-client";
import { actDepthLabel, canSee, terms } from "@fireside/domain";
import { Action, Button, Collapsible, InnerThought, Narration, PrivateInset, Speech, StageCue } from "@fireside/ui";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { ScenePlate } from "./ScenePlate";
import { VirtualEvents } from "./VirtualEvents";
import { createAnnouncementThrottle } from "./announcementThrottle";
import { useChannelScope } from "../../shared/view/channelScope";
import { useLiveTurns } from "../../entities/channel";
import type { LiveTurnState } from "../../shared/api/qk";
import { useStoryThemeSurface } from "../../features/themes/useStoryThemeSurface";
import { ActVoiceActions, ScriptVoiceProvider, VoiceLineControl } from "../voice/ScriptVoice";
import "../events/events.css";

const SUB_CHANNEL_LABELS: Partial<Record<string, string>> = terms.subChannel;

type Item = { kind: "event"; event: Event } | { kind: "inset"; subId: string; subKind: string; events: Event[] };

function groupEvents(events: Event[]): Item[] {
  const items: Item[] = [];
  const insets = new Map<string, Extract<Item, { kind: "inset" }>>();
  for (const e of events) {
    if (!e.sub_channel_id) {
      items.push({ kind: "event", event: e });
      continue;
    }
    const subKind = e.sub_channel?.kind ?? (e.kind === "direction_note" ? "director" : "private");
    const groupId = subKind === "director" ? "director-notes" : e.sub_channel_id;
    let inset = insets.get(groupId);
    if (!inset) {
      inset = { kind: "inset", subId: groupId, subKind, events: [] };
      insets.set(groupId, inset);
      items.push(inset);
    }
    inset.events.push(e);
  }
  return items;
}

const unquote = (text: string) => text.replace(/^[“"「]|[”"」]$/g, "");

/** 进行中的演员回合：模型写到哪里显示到哪里，末尾一个光标；落库的事件到达后由它们替换。 */
function LiveTurnLine({ turn, seatName }: { turn: LiveTurnState; seatName: (id: string) => string }) {
  const who = seatName(turn.seatId);
  const caret = <span className="script-live-caret" aria-hidden="true" />;
  const lines = <div className="script-live-turn" aria-busy="true">
    {turn.speech ? <div className="script-event script-event-speech"><Speech speaker={who}>{unquote(turn.speech)}{turn.action ? null : caret}</Speech></div> : null}
    {turn.action ? <div className="script-event script-event-action"><Action actor={who}>{turn.action}{caret}</Action></div> : null}
  </div>;
  return turn.subChannelId ? <PrivateInset tone="private" label={terms.subChannel.private}>{lines}</PrivateInset> : lines;
}

export function EventLine({ e, seatName, onInspectSeat }: { e: Event; seatName: (id: string) => string; onInspectSeat?: (id: string, actId: string) => void }) {
  const authorSeatId = "seat_id" in e.author ? e.author.seat_id : null;
  const name = "seat_id" in e.author ? seatName(e.author.seat_id) : e.author.role === "driver" ? terms.narrator : "";
  const who = authorSeatId && onInspectSeat ? <Button className="script-speaker-button" aria-label={`查看${name}的人物信息`} onClick={() => { onInspectSeat(authorSeatId, e.act_id); }}>{name}</Button> : name;
  switch (e.kind) {
    case "speech":
      return <Speech speaker={who}>{unquote(e.content.text)}</Speech>;
    case "action":
      return <Action actor={who}>{e.content.text}</Action>;
    case "inner_monologue":
      return <InnerThought who={who} label={terms.innerThought}>{e.content.text}</InnerThought>;
    case "narration":
      return <Narration who={terms.narrator}>{e.content.text}</Narration>;
    case "degraded_summary":
    case "adjudication_result":
    case "system":
      return <StageCue>{e.content.text}</StageCue>;
    default:
      return (
        <p>
          <small>{who}</small> {e.content.text}
        </p>
      );
  }
}

/** 稿纸：按幕分块，旧幕折叠，当前幕展开。 */
export function ScriptPaper({ screen, seatName, footer, selectedActId, focusActId, onInspectSeat, layout = "all-acts", toolbar, showEvents }: { layout?: "single-act" | "all-acts"; toolbar?: ReactNode; showEvents?: boolean; screen: ScreenView; seatName: (id: string) => string; footer?: ReactNode; selectedActId?: string | null; focusActId?: string | null; onInspectSeat?: (id: string, actId: string) => void }) {
  const { channelId, viewMode } = useChannelScope();
  const liveTurns = useLiveTurns().data ?? [];
  const liveLength = liveTurns.reduce((sum, turn) => sum + turn.speech.length + turn.action.length, 0);
  const isAuthor = viewMode.kind === "author";
  const surface = useStoryThemeSurface();
  const [localInspectEvents, setInspectEvents] = useState(false);
  const inspectEvents = showEvents ?? localInspectEvents;
  const [selectedEvent, setSelectedEvent] = useState<string | null>(null);
  const focusedAct = useRef<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [announcement, setAnnouncement] = useState({ channelId, text: "" });
  const announcer = useRef<ReturnType<typeof createAnnouncementThrottle> | null>(null);
  const eventCount = screen.acts.reduce((sum, act) => sum + act.events.length, 0);
  const observedEvents = useRef({ channelId, count: eventCount });
  useEffect(() => {
    const onScroll = () => { follow.current = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 96; };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => { window.removeEventListener("scroll", onScroll); };
  }, []);
  useEffect(() => {
    const throttle = createAnnouncementThrottle((text) => { setAnnouncement({ channelId, text }); });
    announcer.current = throttle;
    return () => { throttle.cancel(); announcer.current = null; };
  }, [channelId]);
  useEffect(() => {
    announcer.current?.update(`稿纸共有 ${String(eventCount)} 条记录`);
    const previous = observedEvents.current;
    observedEvents.current = { channelId, count: eventCount };
    if (previous.channelId === channelId && eventCount > previous.count && !focusActId && follow.current) end.current?.scrollIntoView({ block: "end" });
  }, [eventCount, focusActId, channelId]);
  useEffect(() => {
    if (liveLength && !focusActId && follow.current) end.current?.scrollIntoView({ block: "end" });
  }, [liveLength, focusActId]);
  useEffect(() => {
    if (!focusActId) { focusedAct.current = null; return; }
    if (focusedAct.current === focusActId) return;
    const element = document.getElementById(`act-${focusActId}`);
    if (!element) return;
    element.querySelector<HTMLButtonElement>(':scope > .fs-collapsible > button[aria-expanded="false"]')?.click();
    element.scrollIntoView({ block: "start" });
    focusedAct.current = focusActId;
  }, [focusActId, screen.acts]);
  const speakers = useMemo(() => new Map(screen.acts.flatMap((block) => block.events.map((e) => [e.id, e.kind === "speech" && "seat_id" in e.author ? seatName(e.author.seat_id) : terms.narrator] as const))), [screen.acts, seatName]);
  const speakerOf = useCallback((eventId: string) => speakers.get(eventId) ?? terms.narrator, [speakers]);
  const renderEvent = (event: Event) => {
    const query = new URLSearchParams({ tab: "events", event: event.id, act: event.act_id });
    if (screen.branch_id) query.set("branch", screen.branch_id);
    return <div className={`script-event script-event-${event.kind}${selectedEvent === event.id ? " is-selected" : ""}`} key={event.id} id={`event-${event.id}`} tabIndex={0}
      onClick={click => { if (window.matchMedia("(hover: none)").matches && !(click.target as HTMLElement).closest("a,button,input,textarea")) setSelectedEvent(selectedEvent === event.id ? null : event.id); }}>
      <EventLine e={event} seatName={seatName} onInspectSeat={onInspectSeat} />
      <VoiceLineControl eventId={event.id} />
      {inspectEvents ? <div className="script-event-detail"><Link className="script-event-detail-link" to={`/channels/${channelId}/world?${query.toString()}`} aria-label={`查看第 ${String(event.seq)} 条事件的详情`}>事件详情</Link></div> : null}
    </div>;
  };
  if (screen.acts.length === 0) return <>{toolbar}<article ref={surface} className="script-paper script-paper-empty"><h2>稿纸还空着</h2><p>{isAuthor ? "写下第一幕的方向并开幕，演出会逐条落在这张稿纸上。" : "驱动席开幕后，演出会逐条落在这张稿纸上。"}</p></article></>;
  return (
    <ScriptVoiceProvider screen={screen} speakerOf={speakerOf}>
    {toolbar}
    <article ref={surface} className={`script-paper${inspectEvents ? " is-inspecting" : ""}`} aria-label={terms.paper}>
      <div className="script-live-status" role="status" aria-live="polite" aria-atomic="true">{announcement.channelId === channelId ? announcement.text : ""}</div>
      {screen.acts.map((b, i) => {
        const last = i === screen.acts.length - 1;
        const selected = selectedActId ? b.act.id === selectedActId : last;
        if (layout === "single-act" && !selected) return null;
        const head = `${actDepthLabel(b.act.depth)}${b.act.title ? `\u3000${b.act.title}` : ""}${b.act.status === "draft" ? "　进行中" : ""}`;
        const live = liveTurns.filter((turn) => turn.actId === b.act.id);
        const body = (
          <div className="script-events">
            {b.events.length === 0 && live.length === 0 ? <p className="script-waiting">本幕暂无演出内容。</p> : null}
            {b.events.length > 200 ? <VirtualEvents events={b.events.filter((event) => event.sub_channel?.kind !== "director" || canSee(viewMode, "directorNotes"))} follow={last && !focusActId} renderEvent={(event) => event.sub_channel_id ? <PrivateInset tone={event.sub_channel?.kind === "ooc" ? "ooc" : event.sub_channel?.kind === "director" ? "gm" : "private"} label={SUB_CHANNEL_LABELS[event.sub_channel?.kind ?? "private"] ?? terms.subChannel.private}>{renderEvent(event)}</PrivateInset> : renderEvent(event)} /> : groupEvents(b.events).map((it) =>
              it.kind === "event" ? (
                renderEvent(it.event)
              ) : it.subKind === "director" && !canSee(viewMode, "directorNotes") ? null : (
                <PrivateInset
                  key={it.subId}
                  tone={it.subKind === "ooc" ? "ooc" : it.subKind === "director" || it.subKind === "adjudication" ? "gm" : "private"}
                  label={`${SUB_CHANNEL_LABELS[it.subKind] ?? terms.subChannel.private}（${String(it.events.length)} 条）`}
                >
                  {it.events.map(renderEvent)}
                </PrivateInset>
              ),
            )}
            {live.map((turn) => <LiveTurnLine key={turn.turnId} turn={turn} seatName={seatName} />)}
          </div>
        );
        return (
          <section className={`script-act${last ? " script-act-current" : ""}`} key={b.act.id} id={`act-${b.act.id}`}>
            {selected ? (
              <>
                {layout === "single-act" ? <ScenePlate actId={b.act.id} part="scene" /> : null}
                <header className="script-act-header"><h2><span className="script-act-depth">{actDepthLabel(b.act.depth)}</span>{b.act.title ?? "未命名幕"}</h2>{layout === "all-acts" ? <div className="script-act-actions"><span className="script-act-status">{b.act.status === "draft" ? "草稿" : "已定稿"}</span><ActVoiceActions actId={b.act.id} eventIds={b.events.map((e) => e.id)} />{b.events.length ? <Button className="button-ghost" aria-pressed={inspectEvents} onClick={() => { setInspectEvents(!inspectEvents); }}>{inspectEvents ? "返回阅读" : "查看事件"}</Button> : null}</div> : null}</header>
                {b.act.scene ? <p className="scene-description">{[b.act.scene.time, b.act.scene.place, b.act.scene.setting === "int" ? "室内" : b.act.scene.setting === "ext" ? "室外" : b.act.scene.setting].filter(Boolean).join(" · ")}</p> : null}
                {layout === "single-act" ? <ScenePlate actId={b.act.id} part="audio" /> : null}
                {body}
              </>
            ) : (
              <Collapsible unmountWhenClosed key={`${b.act.id}-${String(selectedActId === b.act.id)}`} summary={head} defaultOpen={selectedActId === b.act.id}>{body}</Collapsible>
            )}
          </section>
        );
      })}
      <div ref={end} />
      {footer}
    </article>
    </ScriptVoiceProvider>
  );
}
