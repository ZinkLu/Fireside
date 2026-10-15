import type { Event, ScreenView } from "@fireside/api-client";
import { actDepthLabel, canSee, terms } from "@fireside/domain";
import { Button, Collapsible, PrivateInset } from "@fireside/ui";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { ScenePlate } from "./ScenePlate";
import { VirtualEvents } from "./VirtualEvents";
import { createAnnouncementThrottle } from "./announcementThrottle";
import { useChannelScope } from "../../shared/view/channelScope";
import { useLiveBlocks, useSeats } from "../../entities/channel";
import type { LiveBlockState } from "../../shared/api/qk";
import { handoffFor, isFresh, useRevealing } from "../../shared/ui/streamingReveal";
import { useFollowLatest } from "../../shared/ui/useFollowLatest";
import { EventLine, LiveBlockLine, TypedText } from "./ScriptLines";
import { authorSeatOf, lineText, sortBlocks } from "./scriptLineText";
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

export { EventLine } from "./ScriptLines";

/** 正在写的块属于哪个分组：主公屏为空串；幕前指令归到「幕前指令」组；私下场次按子场次。 */
const liveGroup = (block: LiveBlockState) => (block.kind === "direction_note" || block.subKind === "director" ? "director-notes" : block.subChannelId ?? "");
const insetTone = (subKind: string) => (subKind === "ooc" ? "ooc" : subKind === "director" || subKind === "adjudication" ? "gm" : "private");
/** 没有接力时也逐字铺开的行：演员席位（由 Agent 出演）写下的言行与念头。 */
const TYPED_KINDS = new Set(["speech", "action", "inner_monologue"]);

/** 稿纸：按幕分块，旧幕折叠，当前幕展开。 */
export function ScriptPaper({ screen, seatName, footer, selectedActId, focusActId, onInspectSeat, layout = "all-acts", toolbar, showEvents }: { layout?: "single-act" | "all-acts"; toolbar?: ReactNode; showEvents?: boolean; screen: ScreenView; seatName: (id: string) => string; footer?: ReactNode; selectedActId?: string | null; focusActId?: string | null; onInspectSeat?: (id: string, actId: string) => void }) {
  const { channelId, viewMode } = useChannelScope();
  const liveBlocks = (useLiveBlocks().data ?? []).filter((block) => liveGroup(block) !== "director-notes" || canSee(viewMode, "directorNotes"));
  const seats = useSeats().data;
  const agentSeats = useMemo(() => new Set((seats ?? []).filter((seat) => seat.occupant.kind === "agent").map((seat) => seat.id)), [seats]);
  const revealing = useRevealing();
  const isAuthor = viewMode.kind === "author";
  const surface = useStoryThemeSurface();
  const [localInspectEvents, setInspectEvents] = useState(false);
  const inspectEvents = showEvents ?? localInspectEvents;
  const [selectedEvent, setSelectedEvent] = useState<string | null>(null);
  const focusedAct = useRef<string | null>(null);
  const [growth, setGrowth] = useState(0);
  const [announcement, setAnnouncement] = useState({ channelId, text: "" });
  const announcer = useRef<ReturnType<typeof createAnnouncementThrottle> | null>(null);
  const eventCount = screen.acts.reduce((sum, act) => sum + act.events.length, 0);
  // 正在看的幕：舞台只显示选中的一幕（缺省最新一幕），剧场显示全部；跟随最新只看这些幕里的增长
  const shownActs = layout === "single-act" ? screen.acts.filter((b, i) => (selectedActId ? b.act.id === selectedActId : i === screen.acts.length - 1)) : screen.acts;
  const shownIds = shownActs.map((b) => b.act.id).join(",");
  const shownCount = shownActs.reduce((sum, act) => sum + act.events.length, 0);
  const writingHere = liveBlocks.some((block) => shownIds.split(",").includes(block.actId));
  const observedShown = useRef({ shownIds, count: shownCount });
  useEffect(() => {
    const throttle = createAnnouncementThrottle((text) => { setAnnouncement({ channelId, text }); });
    announcer.current = throttle;
    return () => { throttle.cancel(); announcer.current = null; };
  }, [channelId]);
  useEffect(() => {
    announcer.current?.update(`稿纸共有 ${String(eventCount)} 条记录`);
  }, [eventCount, channelId]);
  useEffect(() => {
    const previous = observedShown.current;
    observedShown.current = { shownIds, count: shownCount };
    if (previous.shownIds === shownIds && shownCount > previous.count) setGrowth((n) => n + 1);
  }, [shownIds, shownCount]);
  // 正在看的幕里有文字在写、在铺开，或刚落下新的一条：平滑跟到最底；用户往上翻就停，回到底部附近再跟。
  // 用 ?act= 选中正在写的那一幕也照样跟；看历史幕时那里不会增长，不会被拉走。
  useFollowLatest({ active: writingHere || revealing, pulse: growth, scope: `${channelId}:${shownIds}` });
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
    // 实时到达的一条：接着写它的那一块显示到的位置铺开；没有接力时，Agent 写的言行念头从头铺开，其余淡入
    const fresh = isFresh(event.id);
    const text = lineText(event.kind, event.content.text);
    const { first, from } = fresh ? handoffFor(event, text) : { first: null, from: null };
    const seat = authorSeatOf(event);
    const typed = from !== null ? from < text.length : fresh && TYPED_KINDS.has(event.kind) && seat !== null && agentSeats.has(seat);
    return <div className={`script-event script-event-${event.kind}${selectedEvent === event.id ? " is-selected" : ""}${fresh && first === null ? " is-fresh" : ""}`} key={event.id} id={`event-${event.id}`} tabIndex={0}
      onClick={click => { if (window.matchMedia("(hover: none)").matches && !(click.target as HTMLElement).closest("a,button,input,textarea")) setSelectedEvent(selectedEvent === event.id ? null : event.id); }}>
      <EventLine e={event} seatName={seatName} onInspectSeat={onInspectSeat} body={typed ? <TypedText event={event} text={text} from={from ?? 0} /> : undefined} />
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
        const live = sortBlocks(liveBlocks.filter((block) => block.actId === b.act.id));
        const items = groupEvents(b.events);
        const liveIn = (group: string) => live.filter((block) => liveGroup(block) === group);
        const renderLive = (blocks: LiveBlockState[]) => blocks.map((block) => <LiveBlockLine key={`${block.unitId}:${block.blockId}`} block={block} seatName={seatName} />);
        const insets = new Set(items.flatMap((it) => (it.kind === "inset" ? [it.subId] : [])));
        // 还没有落库事件的子场次（例如第一条幕前指令正在写）：先开一个分组放正在写的块
        const virtual = b.events.length > 200;
        const pending = [...new Set(live.map(liveGroup))].filter((group) => group !== "" && (virtual || !insets.has(group)));
        const body = (
          <div className="script-events">
            {b.events.length === 0 && live.length === 0 ? <p className="script-waiting">本幕暂无演出内容。</p> : null}
            {virtual ? <VirtualEvents events={b.events.filter((event) => event.sub_channel?.kind !== "director" || canSee(viewMode, "directorNotes"))} follow={last} renderEvent={(event) => event.sub_channel_id ? <PrivateInset tone={insetTone(event.sub_channel?.kind ?? "private")} label={SUB_CHANNEL_LABELS[event.sub_channel?.kind ?? "private"] ?? terms.subChannel.private}>{renderEvent(event)}</PrivateInset> : renderEvent(event)} /> : items.map((it) =>
              it.kind === "event" ? (
                renderEvent(it.event)
              ) : it.subKind === "director" && !canSee(viewMode, "directorNotes") ? null : (
                <PrivateInset
                  key={it.subId}
                  tone={insetTone(it.subKind)}
                  label={`${SUB_CHANNEL_LABELS[it.subKind] ?? terms.subChannel.private}（${String(it.events.length)} 条）`}
                  note={liveIn(it.subId).length ? <span className="script-inset-writing">正在写</span> : undefined}
                >
                  {it.events.map(renderEvent)}
                  {renderLive(liveIn(it.subId))}
                </PrivateInset>
              ),
            )}
            {pending.map((group) => {
              const blocks = liveIn(group);
              const subKind = group === "director-notes" ? "director" : blocks[0]?.subKind ?? "private";
              return <PrivateInset key={`live:${group}`} tone={insetTone(subKind)} label={SUB_CHANNEL_LABELS[subKind] ?? terms.subChannel.private} note={<span className="script-inset-writing">正在写</span>}>{renderLive(blocks)}</PrivateInset>;
            })}
            {renderLive(liveIn(""))}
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
      {footer}
    </article>
    </ScriptVoiceProvider>
  );
}
