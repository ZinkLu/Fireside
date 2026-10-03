import { isFullActDetail, type Event, type ScreenView } from "@fireside/api-client";
import { actDepthLabel, terms } from "@fireside/domain";
import { Button, Select, TextInput } from "@fireside/ui";
import { useId, useRef, useState } from "react";
import { Link } from "react-router";
import { useActDetail, useChannel, useScreen, useSeats } from "../../entities/channel";
import { Icon } from "../../shared/ui/Icon";
import { QueryState } from "../../shared/ui/QueryState";
import { useChannelScope } from "../../shared/view/channelScope";
import {
  chronicleEntries, eventAuthorKey, filterChronicle, sceneLabel, selectedChronicleEntry,
  type ChronicleEntry, type EventFilters,
} from "./eventChronicleModel";
import "./events.css";
import { EventGraph } from "./EventGraph";

const EMPTY_FILTERS: EventFilters = { search: "", kind: "", author: "", actId: "" };

function sourceLabel(event: Event): string {
  const kind = event.sub_channel?.kind ?? event.sub_channel_kind;
  return kind ? terms.subChannel[kind] : event.sub_channel_id ? "子场景" : "主舞台";
}

function timestamp(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "未记录" : date.toLocaleString("zh-CN", {
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}

function EventDetail({ entry, seatName, authorName, branchId }: {
  entry: ChronicleEntry;
  seatName: (id: string) => string;
  authorName: (event: Event) => string;
  branchId: string;
}) {
  const { channelId, viewMode } = useChannelScope();
  const { event, block } = entry;
  const detailQuery = useActDetail(block.act.id);
  const detail = detailQuery.data;
  const fullDetail = viewMode.kind === "author" && detail && isFullActDetail(detail) ? detail : undefined;
  const present = detail?.record.present_seat_ids ?? block.present_seat_ids;
  const achievement = fullDetail?.record.summary?.achievement.filter((item) => item.evidence_event_ids.includes(event.id)) ?? [];
  const deviations = fullDetail?.record.summary?.deviations.filter((item) => item.evidence_event_ids.includes(event.id)) ?? [];
  const audience = [...new Set(event.audience_seat_ids)];
  const source = sourceLabel(event);
  const stageParams = new URLSearchParams({ branch: branchId, act: block.act.id });
  const scene = sceneLabel(block);
  return <>
    <div className="event-reader-byline"><span className={`event-kind kind-${event.kind}`}>{terms.eventKind[event.kind]}</span><span>{authorName(event)}</span><span className="event-reader-seq">#{String(event.seq).padStart(3, "0")}</span></div>
    <div className={`event-reader-content kind-${event.kind}`}><p>{event.content.text || "此条记录没有正文。"}</p></div>
    <section className="event-context" aria-label="发生场景">
      <div className="event-context-title"><Icon name="book" size={15} /><span>{actDepthLabel(block.act.depth)}</span><span>{block.act.status === "draft" ? "进行中" : block.act.status === "discarded" ? "已弃稿" : "已定稿"}</span></div>
      <h4>{block.act.title ?? "未命名幕"}</h4>
      {scene ? <p>{scene}</p> : null}
      <Link to={`/channels/${channelId}?${stageParams.toString()}`}>在稿纸中查看 <Icon name="arrow" size={14} /></Link>
    </section>
    <dl className="event-detail-meta">
      <div><dt>来源</dt><dd>{source}{event.kind === "inner_monologue" ? " · 内心记录" : ""}</dd></div>
      <div><dt>可见席位</dt><dd>{audience.length ? <div className="event-person-tags">{audience.map((id) => <span key={id}>{seatName(id)}</span>)}</div> : "未指定席位"}</dd></div>
      {present ? <div><dt>本幕在场</dt><dd>{present.length ? <div className="event-person-tags">{present.map((id) => <span key={id}>{seatName(id)}</span>)}</div> : "未记录在场席位"}</dd></div> : null}
      <div><dt>记录时间</dt><dd><time dateTime={event.created_at}>{timestamp(event.created_at)}</time></dd></div>
    </dl>
    {detailQuery.isError ? <div className="event-detail-error"><span>场次详情加载失败。</span><Button onClick={() => { void detailQuery.refetch(); }}>重试</Button></div> : null}
    {achievement.length || deviations.length ? <section className="event-evidence"><h4>纪要引用</h4><p>本条记录被本幕纪要用作依据。</p>{achievement.map((item, index) => <div key={`goal-${String(index)}`}><span>{item.status === "achieved" ? "已达成" : item.status === "partial" ? "部分达成" : "未达成"}</span><p>{item.goal}</p></div>)}{deviations.map((item, index) => <div key={`deviation-${String(index)}`}><span>{item.kind === "within_direction" ? "方向内变化" : "方向外变化"}</span><p>{item.text}</p></div>)}</section> : null}
  </>;
}

function ChronicleContent({ screen, branchId, initialEventId }: { screen: ScreenView; branchId: string; initialEventId?: string }) {
  const { channelId, viewMode } = useChannelScope();
  const seats = useSeats().data ?? [];
  const channel = useChannel(channelId).data;
  const seatName = (id: string) => {
    const seat = seats.find((item) => item.id === id);
    return seat?.role === "driver" ? (channel?.permissions.driver_label ?? "") || "驱动席" : seat?.entity?.name ?? "未命名席位";
  };
  const authorName = (event: Event) => "seat_id" in event.author ? seatName(event.author.seat_id)
    : event.author.role === "driver" ? (channel?.permissions.driver_label ?? "") || "驱动席" : "系统";
  const [filters, setFilters] = useState<EventFilters>(EMPTY_FILTERS);
  const [selectedId, setSelectedId] = useState<string | null>(initialEventId ?? null);
  const [newestFirst, setNewestFirst] = useState(false);
  const [view, setView] = useState<"graph" | "list">("graph");
  const readerHeading = useRef<HTMLHeadingElement>(null);
  const headingId = useId();
  const entries = chronicleEntries(screen);
  const filtered = filterChronicle(entries, filters, authorName);
  const ordered = newestFirst ? [...filtered].reverse() : filtered;
  const selected = selectedChronicleEntry(ordered, selectedId);
  const selectedIndex = selected ? ordered.indexOf(selected) : -1;
  const kinds = [...new Set(entries.map(({ event }) => event.kind))];
  const authors = [...new Map(entries.map(({ event }) => [eventAuthorKey(event), authorName(event)])).entries()];
  const filteredBlocks = screen.acts.map((block) => ({ ...block, entries: ordered.filter((entry) => entry.block.act.id === block.act.id) })).filter((block) => block.entries.length);
  const blocks = newestFirst ? [...filteredBlocks].reverse() : filteredBlocks;
  const hasFilters = Boolean(filters.search || filters.kind || filters.author || filters.actId);
  const initialUnavailable = Boolean(initialEventId && !entries.some(({ event }) => event.id === initialEventId));
  const selectEntry = (entry: ChronicleEntry) => {
    setSelectedId(entry.event.id);
    if (window.matchMedia("(max-width: 1050px)").matches) readerHeading.current?.focus();
  };
  const updateFilter = (key: keyof EventFilters, value: string) => { setFilters((current) => ({ ...current, [key]: value })); };

  return <section className="event-chronicle" aria-label="事件记录">
    <header className="event-chronicle-header"><div><h2>事件记录</h2><p>{viewMode.kind === "author" ? "按发生顺序查看当前故事线的记录。" : "仅包含当前席位可见的记录。"}</p></div><div className="event-header-actions"><div className="event-view-switch" role="group" aria-label="事件显示方式"><Button aria-pressed={view === "graph"} onClick={() => { setView("graph"); }}>图谱</Button><Button aria-pressed={view === "list"} onClick={() => { setView("list"); }}>列表</Button></div><div className="event-chronicle-count"><strong>{entries.length}</strong><span>条记录</span><i aria-hidden="true" /><strong>{screen.acts.length}</strong><span>幕</span></div></div></header>
    <div className="event-filters"><label className="event-search"><Icon name="search" size={17} /><TextInput aria-label="搜索事件内容、人物或场景" value={filters.search} onChange={(value) => { updateFilter("search", value); }} placeholder="搜索内容、人物或场景" type="search" /></label><Select aria-label="按事件类型筛选" value={filters.kind} options={[{ value: "", label: "所有类型" }, ...kinds.map((kind) => ({ value: kind, label: terms.eventKind[kind] }))]} onChange={(value) => { updateFilter("kind", value); }} /><Select aria-label="按记录者筛选" value={filters.author} options={[{ value: "", label: "所有人物与记录者" }, ...authors.map(([value, label]) => ({ value, label }))]} onChange={(value) => { updateFilter("author", value); }} />{view === "list" ? <Button className="event-order" aria-pressed={newestFirst} onClick={() => { setNewestFirst(!newestFirst); }}>{newestFirst ? "最新在前 ↓" : "从头阅读 ↑"}</Button> : null}</div>
    {initialUnavailable ? <p className="event-inline-note" role="status">此事件不在当前视图或故事线中。</p> : null}
    <div className="event-result-bar"><div><Select aria-label="按幕筛选" value={filters.actId} options={[{ value: "", label: "全部场次" }, ...screen.acts.map(({ act }) => ({ value: act.id, label: `${actDepthLabel(act.depth)} · ${act.title ?? "未命名幕"}` }))]} onChange={(value) => { updateFilter("actId", value); }} /><span aria-live="polite">{filtered.length} 条{hasFilters ? "匹配" : "记录"}</span></div>{hasFilters ? <Button onClick={() => { setFilters(EMPTY_FILTERS); }}>清除筛选</Button> : null}</div>
    {!ordered.length ? <div className="event-empty"><Icon name="clock" size={28} /><h3>{entries.length ? "没有匹配的事件" : "暂无事件记录"}</h3><p>{entries.length ? "调整关键词、类型或人物筛选。" : viewMode.kind === "author" ? "幕中产生的台词、动作和旁白会在这里按顺序记录。" : "当前席位尚无可见记录。"}</p>{hasFilters ? <Button onClick={() => { setFilters(EMPTY_FILTERS); }}>清除筛选</Button> : null}</div> : <div className={`event-workspace${view === "graph" ? " is-graph" : ""}`}>
      {view === "graph" ? <EventGraph key={`${filters.actId}:${filters.kind}:${filters.author}:${filters.search}`} branchId={branchId} entries={filtered} search={filters.search} kind={filters.kind} author={filters.author} initialEventId={initialEventId} selectedId={selected?.event.id ?? null} actDepth={screen.acts.find((block) => block.act.id === filters.actId)?.act.depth} onSelect={selectEntry} /> : <div className="event-timeline" aria-label="按幕排列的事件">{blocks.map((block) => <section className="event-act-group" key={block.act.id}>
        <header className="event-act-heading"><span className="event-act-number">{String(block.act.depth).padStart(2, "0")}</span><div><div><span>{actDepthLabel(block.act.depth)}</span>{block.act.status === "draft" ? <span className="event-live">进行中</span> : null}{block.is_key_act ? <span>{terms.keyAct}</span> : null}</div><h3>{block.act.title ?? "未命名幕"}</h3>{sceneLabel(block) ? <p>{sceneLabel(block)}</p> : null}</div><small>{block.entries.length} 条</small></header>
        <ol className="event-records">{block.entries.map((entry) => <li key={entry.event.id}><Button type="button" className={`event-record kind-${entry.event.kind}${selected?.event.id === entry.event.id ? " is-selected" : ""}`} onClick={() => { selectEntry(entry); }} aria-pressed={selected?.event.id === entry.event.id} aria-controls={headingId}>
          <span className="event-record-marker" aria-hidden="true">{entry.event.kind === "speech" ? "“" : entry.event.kind === "action" ? "↗" : entry.event.kind === "inner_monologue" ? "…" : "·"}</span>
          <span className="event-record-body"><span className="event-record-meta"><strong>{authorName(entry.event)}</strong><span>{terms.eventKind[entry.event.kind]}</span>{entry.event.sub_channel_id ? <span className="event-source-label">{sourceLabel(entry.event)}</span> : null}<small>#{String(entry.event.seq).padStart(3, "0")}</small></span><span className="event-record-text">{entry.event.content.text || "此条记录没有正文。"}</span><span className="event-record-open">查看详情 <Icon name="arrow" size={13} /></span></span>
        </Button></li>)}</ol>
      </section>)}</div>}
      {selected ? <aside className="event-reader" aria-labelledby={headingId}><header className="event-reader-header"><h3 id={headingId} ref={readerHeading} tabIndex={-1}>事件详情</h3><div><Button aria-label="上一条事件" disabled={selectedIndex <= 0} onClick={() => { const previous = ordered.at(selectedIndex - 1); if (previous) setSelectedId(previous.event.id); }}>←</Button><span>{selectedIndex + 1} / {ordered.length}</span><Button aria-label="下一条事件" disabled={selectedIndex >= ordered.length - 1} onClick={() => { const next = ordered.at(selectedIndex + 1); if (next) setSelectedId(next.event.id); }}>→</Button></div></header><EventDetail entry={selected} seatName={seatName} authorName={authorName} branchId={branchId} /></aside> : null}
    </div>}
  </section>;
}

export function EventChronicle({ branchId, initialEventId }: { branchId: string; initialEventId?: string }) {
  const { channelId, asSeat } = useChannelScope();
  const screen = useScreen(branchId);
  return <QueryState q={screen} loading="正在加载事件记录…">{(data) => <ChronicleContent key={`${channelId}:${asSeat}:${branchId}:${initialEventId ?? ""}`} screen={data} branchId={branchId} initialEventId={initialEventId} />}</QueryState>;
}
