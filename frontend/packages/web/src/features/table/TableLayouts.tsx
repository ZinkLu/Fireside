import type { GameDetail, GameDraft, GameEvent, SeatDetail } from "@fireside/api-client";
import { paceLabels, presentSeatCount, seatNameOf } from "@fireside/domain";
import type { ModuleThemeSpec } from "@fireside/theme";
import {
  Button,
  ChapterList,
  Drawer,
  FollowLatestCue,
  groupStateRuns,
  PanelSection,
  preventOrphanMiddleDot,
  SceneHeading,
  ScenePaceBadge,
  TableDockCard,
  TableOptionsMenu,
  TableTopBar,
  Tabs,
  ThinkingCue,
  UnreadDot,
  useFollowLatest,
  useTableDockMetrics,
  WingResizeHandle,
  type PlaybackSourceEvent,
  type StoryPlaybackController,
} from "@fireside/ui";
import type { UseQueryResult } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import { Link } from "react-router";
import { gameViewKey } from "../../shared/api/qk";
import { APP_MODULES } from "../../shared/modules";
import { useReadingPrefs } from "../../shared/readingPrefs";
import { Icon } from "../../shared/ui/Icon";
import { QueryState } from "../../shared/ui/QueryState";
import { CastList } from "./CastList";
import { EndedDockBar, EndedSummary } from "./EndedSummary";
import { ImmersiveStage } from "./ImmersiveStage";
import { immersiveFocus } from "./immersiveStory";
import type { MessageSubTab } from "./MessagesPanel";
import {
  PANEL_ICONS,
  panelLabel,
  type LeftPanelKey,
  type PanelKey,
  type RightPanelKey,
  type TableRoleMode,
} from "./panels";
import { PanelBody } from "./panelBody";
import { MobileSceneBanner, SceneBackdrop, StandingPortrait } from "./SceneArt";
import { EventLine, GameDraftLine, StateRunLine } from "./StoryFeed";
import { extractSceneChapters, sceneHeadingOf } from "./tableIndex";
import { clampWingWidth, resolveTableWidths, TABLE_WING_LIMITS } from "./tableLayoutPrefs";
import { activeSpeakerAt, sceneImageAt } from "./tableVisuals";
import "./immersive-story.css";

interface TableGridStyle extends CSSProperties {
  "--table-left"?: string;
  "--table-right"?: string;
}

export interface LivePlaybackEvent extends PlaybackSourceEvent {
  readonly raw: GameEvent;
}

export interface TableCtx {
  game: GameDetail;
  storyView: "stream" | "immersive";
  onChangeStoryView: (view: "stream" | "immersive") => void;
  roleMode: TableRoleMode;
  isGuest: boolean;
  /** Collapse the right interactive wing below 1100px. */
  compact: boolean;
  /** Collapse the left reference wing below 900px. */
  narrow: boolean;
  leftCollapsed: boolean;
  rightCollapsed: boolean;
  leftWidth: number;
  rightWidth: number;
  onToggleLeft: () => void;
  onToggleRight: () => void;
  onChangeLeftWidth: (next: number) => void;
  onCommitLeftWidth: (next: number) => void;
  onResetLeftWidth: () => void;
  onChangeRightWidth: (next: number) => void;
  onCommitRightWidth: (next: number) => void;
  onResetRightWidth: () => void;
  /** Read-only reference panels anchored in the left wing. */
  leftPanels: LeftPanelKey[];
  leftPanel: LeftPanelKey;
  openLeft: (key: LeftPanelKey) => void;
  /** Interactive / writable panels anchored in the right wing. */
  rightPanels: RightPanelKey[];
  rightPanel: RightPanelKey;
  openRight: (key: RightPanelKey) => void;
  /** The active drawer page on compact/mobile viewports, or null while closed. */
  sheet: PanelKey | null;
  openSheet: (key: PanelKey) => void;
  closeSheet: () => void;
  unread: Partial<Record<PanelKey, boolean>>;
  tabPulse: Partial<Record<PanelKey, number>>;
  unreadWhisper: boolean;
  messageTab: MessageSubTab;
  onChangeMessageTab: (next: MessageSubTab) => void;
  me: SeatDetail | null;
  seen: ReadonlySet<string>;
  connection: string;
  onTraces: () => void;
  onOpenSeats: () => void;
  events: UseQueryResult<GameEvent[]>;
  historicalEvents: readonly GameEvent[];
  playback: StoryPlaybackController<LivePlaybackEvent>;
  onDraftProgress: (seatId: string, shown: number) => void;
  drafts: GameDraft[];
  thinking: string | null;
  earlier: { available: boolean; load: { isPending: boolean; mutate: () => void } };
  isRollStaging: (eventId: string) => boolean;
  landedRollId: string | null;
  rollPrompt: ReactNode;
  rollMine: boolean;
  myTurn: boolean;
  showEnded: boolean;
  dockErrorStrip?: ReactNode;
  dockNotice?: ReactNode;
  dockPlaybackCard?: ReactNode;
  dockStatusCard?: ReactNode;
  composer: ReactNode;
  highlightedEventId: string | null;
  onJumpToEvent: (eventId: string) => void;
  theme: ModuleThemeSpec;
  themePresets: readonly ModuleThemeSpec[];
  onSelectThemePreset: (presetId: string) => void;
  onSelectCustomColor: (hex: string) => void;
}

const statusText = (game: GameDetail) => game.status === "active" ? paceLabels[game.pace] : "已结束";

/** The feed cue for the AI step in flight; arriving text replaces it with the draft itself. */
function thinkingLabel(game: GameDetail, seatId: string): string | undefined {
  const gm = game.seats.find((seat) => seat.id === seatId)?.role === "gm";

  if (game.working_phase === "preparing") return "GM 正在准备开场";

  if (game.working_phase === "thinking") return gm ? "GM 正在构思" : `${seatNameOf(game.seats, seatId)}正在斟酌`;

  return undefined;
}

function tabContent(ctx: TableCtx, key: PanelKey): ReactNode {
  const unread = Boolean(ctx.unread[key]);
  const pulse = ctx.tabPulse[key];
  const privateDot = ((key === "messages" || key === "archive") && ctx.unreadWhisper) || key === "note";

  return (
    <>
      {panelLabel(key, ctx.roleMode)}
      {unread ? <UnreadDot privateTone={privateDot} pulseKey={pulse} /> : null}
    </>
  );
}

/** Available drawer pages for compact (right wing only) or narrow (both wings) viewports. */
function sheetKeys(ctx: TableCtx): PanelKey[] {
  if (ctx.narrow) return [...ctx.leftPanels, ...ctx.rightPanels];

  return [...ctx.rightPanels];
}

/** Up to four compact tabs along the phone bottom bar; scene lives in the topbar bookmark button. */
function phoneTabKeys(ctx: TableCtx): PanelKey[] {
  const combined: PanelKey[] = [
    ...ctx.leftPanels.filter((key) => key !== "scene"),
    ...ctx.rightPanels,
  ];

  return combined.slice(0, 4);
}

// Transcript

/** Show existing history immediately and play live arrivals serially beat-by-beat. */
function FeedLines({ ctx }: { ctx: TableCtx }) {
  const { game, historicalEvents, playback, drafts, thinking, highlightedEventId, onDraftProgress } = ctx;
  const canInspectPrivate = Boolean(game.gm);
  const immersive = ctx.storyView === "immersive";
  const focus = immersiveFocus(historicalEvents, playback.visibleBeats);

  const historyRuns = useMemo(
    () => groupStateRuns(historicalEvents, (event) => event.kind === "state" && Boolean(event.detail.state)),
    [historicalEvents],
  );

  const liveRuns = useMemo(
    () => groupStateRuns(
      playback.visibleBeats,
      (beat) => beat.event.raw.kind === "state" && Boolean(beat.event.raw.detail.state),
    ),
    [playback.visibleBeats],
  );

  const lastHistoricalEvent = historicalEvents.at(-1);
  const showFutureLiveIndicators = !playback.hasLocalWork;

  return (
    <>
      {ctx.earlier.available ? (
        <div className="fs-feed__earlier">
          <Button variant="ghost" size="sm" loading={ctx.earlier.load.isPending} onClick={() => { ctx.earlier.load.mutate(); }}>
            查看更早的记录
          </Button>
        </div>
      ) : null}
      {historyRuns.map((run) => {
        if (run.kind === "states") {
          return (
            <StateRunLine
              key={run.items[0].item.id}
              events={run.items.map((entry) => entry.item)}
              seats={game.seats}
              canInspectPrivate={canInspectPrivate}
              highlightedEventId={highlightedEventId}
              hidden={immersive && (run.items.at(-1)?.item.seq ?? 0) < (focus.event?.seq ?? 0)}
            />
          );
        }

        const { item: event, index } = run;

        return (
          <EventLine
            key={event.id}
            event={event}
            previous={historicalEvents[index - 1]}
            seats={game.seats}
            images={game.images}
            canInspectPrivate={canInspectPrivate}
            highlighted={highlightedEventId === event.id}
            hidden={immersive && event.id !== focus.event?.id && event.seq < (focus.event?.seq ?? 0)}
          />
        );
      })}
      {liveRuns.map((run) => {
        if (run.kind === "states") {
          return (
            <StateRunLine
              key={run.items[0].item.beatId}
              events={run.items.map((entry) => entry.item.event.raw)}
              seats={game.seats}
              canInspectPrivate={canInspectPrivate}
              highlightedEventId={highlightedEventId}
              hidden={immersive && (run.items.at(-1)?.item.event.raw.seq ?? 0) < (focus.event?.seq ?? 0)}
            />
          );
        }

        const { item: beat, index } = run;
        const event = beat.event.raw;
        const previousBeat = index > 0 ? playback.visibleBeats[index - 1] : undefined;
        const previousEvent = previousBeat ? previousBeat.event.raw : lastHistoricalEvent;
        const isActiveStreaming = index === playback.activeIndex && beat.streamable && !playback.activeSettled;

        return (
          <EventLine
            key={beat.beatId}
            event={event}
            previous={previousEvent}
            seats={game.seats}
            textOverride={beat.partCount > 1 ? beat.text : undefined}
            anchorId={beat.partIndex === 0 ? undefined : null}
            continuation={beat.partIndex > 0}
            lastPart={beat.partIndex === beat.partCount - 1}
            images={game.images}
            reveal={isActiveStreaming}
            from={isActiveStreaming ? playback.activeFrom : undefined}
            onRevealComplete={isActiveStreaming ? playback.markActiveSettled : undefined}
            stagingRoll={event.kind === "roll" && ctx.isRollStaging(event.id)}
            landedRoll={event.kind === "roll" && ctx.landedRollId === event.id}
            canInspectPrivate={canInspectPrivate}
            highlighted={beat.partIndex === 0 && highlightedEventId === event.id}
            hidden={immersive && beat.beatId !== focus.beatId && event.seq <= (focus.event?.seq ?? 0)}
          />
        );
      })}
      {showFutureLiveIndicators ? (
        <>
          {drafts.map((draft) => (
            <GameDraftLine
              key={`${draft.seat_id}:${draft.field}`}
              draft={draft}
              seats={game.seats}
              images={game.images}
              onProgress={(next) => { onDraftProgress(draft.seat_id, next); }}
            />
          ))}
          {thinking && !drafts.some((draft) => draft.seat_id === thinking) ? (
            <ThinkingCue
              name={seatNameOf(game.seats, thinking)}
              gm={game.seats.find((seat) => seat.id === thinking)?.role === "gm"}
              label={thinkingLabel(game, thinking)}
            />
          ) : null}
          {game.status === "ended" ? (
            <EndedSummary game={game} isGuest={ctx.isGuest} />
          ) : null}
        </>
      ) : null}
    </>
  );
}

function Feed({ ctx }: { ctx: TableCtx }) {
  return <QueryState q={ctx.events}>{() => <FeedLines ctx={ctx} />}</QueryState>;
}

function StoryViewSwitch({ ctx }: { ctx: TableCtx }) {
  return (
    <div className="fs-story-view-switch" role="group" aria-label="故事视图">
      <Button size="sm" variant="ghost" aria-pressed={ctx.storyView === "stream"} onClick={() => { ctx.onChangeStoryView("stream"); }}>事件流</Button>
      <Button size="sm" variant="ghost" aria-pressed={ctx.storyView === "immersive"} onClick={() => { ctx.onChangeStoryView("immersive"); }}>沉浸视图</Button>
    </div>
  );
}

function tableVisualFrame(ctx: TableCtx) {
  const events = ctx.events.data ?? [];
  const focus = immersiveFocus(ctx.historicalEvents, ctx.playback.visibleBeats);
  const cursor = ctx.playback.hasLocalWork ? focus.cursorSeq : undefined;
  const sceneEvent = cursor === undefined ? undefined : [...events].reverse().find((event) => event.kind === "scene" && event.seq <= cursor);
  const heading = sceneEvent ? sceneHeadingOf(sceneEvent) : undefined;

  return {
    scene: sceneImageAt(ctx.game, events, cursor),
    speaker: activeSpeakerAt(ctx.game, events, ctx.drafts, cursor),
    title: cursor === undefined ? ctx.game.scene_title : (heading?.title ?? ""),
    time: cursor === undefined ? ctx.game.scene_time : (heading?.meta ?? ""),
  };
}

type TableFollow = ReturnType<typeof useFollowLatest>;

function useTableFollow(ctx: TableCtx, scroller: RefObject<HTMLElement | null>) {
  const releasedLastSeq = ctx.playback.visibleBeats.at(-1)?.event.raw.seq ?? ctx.historicalEvents.at(-1)?.seq ?? 0;
  const visibleBeatCount = ctx.playback.visibleBeats.length;
  const draftPulse = !ctx.playback.hasLocalWork ? ctx.drafts.reduce((sum, draft) => sum + draft.text.length, 0) : 0;
  const endedPulse = !ctx.playback.hasLocalWork && ctx.game.status === "ended" ? 1 : 0;
  const itemPulse = releasedLastSeq + endedPulse;

  return useFollowLatest({
    container: scroller,
    active: !ctx.playback.activeSettled || (!ctx.playback.hasLocalWork && (ctx.drafts.length > 0 || Boolean(ctx.thinking))),
    pulse: itemPulse + visibleBeatCount + draftPulse + (!ctx.playback.hasLocalWork && ctx.thinking ? 1 : 0) + (ctx.game.pending_roll ? 1 : 0),
    itemPulse,
    viewKey: `${ctx.game.id}:${gameViewKey(ctx.game)}`,
  });
}

function DockFollow({ ctx, follow }: { ctx: TableCtx; follow: TableFollow }) {
  const mine = ctx.game.my_seat_id;
  const attention = Boolean(!ctx.showEnded && mine && (ctx.game.pending_roll?.seat_id === mine || ctx.game.pending_speakers.includes(mine)));

  return (
    <FollowLatestCue
      away={follow.away}
      unread={follow.unread}
      attention={attention}
      className="fs-latest-cue--dock"
      onJump={() => {
        ctx.playback.flushLatest();
        follow.jumpToLatest();
      }}
    />
  );
}

function SceneInfo({ ctx }: { ctx: TableCtx }) {
  const { game } = ctx;

  const chapters = useMemo(
    () => extractSceneChapters(ctx.events.data ?? [], game.scene_title),
    [ctx.events.data, game.scene_title],
  );

  return (
    <div className="fs-col__pad fs-panel-stack">
      <SceneHeading title={game.scene_title || undefined} meta={game.scene_time || undefined} />

      <PanelSection
        title="在场"
        meta={presentSeatCount(game.seats)}
        actions={(
          <ScenePaceBadge
            pace={game.status === "active" ? game.pace : "ended"}
            label={statusText(game)}
            live={game.status === "active" && game.pace !== "paused"}
          />
        )}
      >
        <CastList game={game} thinking={ctx.thinking} isGuest={ctx.isGuest} />
      </PanelSection>

      {chapters.length > 0 ? (
        <PanelSection title="本局幕次" meta={chapters.length}>
          <ChapterList
            items={chapters}
            onSelect={(chapter) => {
              const target = chapters.find((item) => item.id === chapter.id);

              if (target) ctx.onJumpToEvent(target.eventId);
            }}
          />
        </PanelSection>
      ) : null}
    </div>
  );
}

/** Render either the scene overview or one of the read-only / interactive panels. */
function WingPanelBody({ ctx, page }: { ctx: TableCtx; page: PanelKey }) {
  if (page === "scene") return <SceneInfo ctx={ctx} />;
  const fill = page === "messages" || page === "ooc" || page === "note";

  return (
    <div className={fill ? "fs-col__fill" : "fs-col__pad"}>
      <PanelBody
        panel={page}
        game={ctx.game}
        me={ctx.me}
        seen={ctx.seen}
        events={ctx.events.data ?? []}
        messageTab={ctx.messageTab}
        onChangeMessageTab={ctx.onChangeMessageTab}
        unreadWhisper={ctx.unreadWhisper}
        onJumpToEvent={ctx.onJumpToEvent}
      />
    </div>
  );
}

/** Invited guests stay at their table. Owners may return to the lobby. */
function BackLink({ ctx, compact = false, large = false }: { ctx: TableCtx; compact?: boolean; large?: boolean }) {
  if (ctx.isGuest) return <span className="fs-topbar__brand" aria-hidden="true"><Icon name="flame" size={18} /></span>;

  const label = `返回${APP_MODULES.home.label}`;

  if (compact || large) {
    return (
      <Link className={`fs-btn fs-btn--ghost fs-btn--icon${large ? " fs-btn--lg" : ""}`} to={APP_MODULES.home.to} aria-label={label} title={label}>
        <Icon name="back" size={20} />
      </Link>
    );
  }

  return (
    <Link className="fs-btn fs-btn--ghost fs-btn--sm fs-topbar__back" to={APP_MODULES.home.to} aria-label={label} title={label}>
      <Icon name="back" size={14} />
      <span>{APP_MODULES.home.label}</span>
    </Link>
  );
}

function ConnectionBadge({ ctx }: { ctx: TableCtx }) {
  if (ctx.connection === "open") return null;

  return <span className="fs-chip fs-chip--warn" role="status">{ctx.connection === "connecting" ? "正在连接…" : "连接中断，正在重连…"}</span>;
}

/** Open collapsed sidebar pages in the drawer on narrower viewports. */
function SheetButtons({ ctx }: { ctx: TableCtx }) {
  return (
    <span className="fs-topbar__sheets" role="group" aria-label="这一局的资料">
      {sheetKeys(ctx).map((key) => {
        const unread = Boolean(ctx.unread[key]);
        const pulse = ctx.tabPulse[key];
        const label = panelLabel(key, ctx.roleMode);
        const privateDot = ((key === "messages" || key === "archive") && ctx.unreadWhisper) || key === "note";

        return (
          <Button
            key={key}
            variant="ghost"
            icon
            aria-label={unread ? `${label}，有新内容` : label}
            title={label}
            aria-pressed={ctx.sheet === key}
            onClick={() => { ctx.openSheet(key); }}
          >
            <Icon name={PANEL_ICONS[key]} size={19} />
            {unread ? <UnreadDot privateTone={privateDot} pulseKey={pulse} /> : null}
          </Button>
        );
      })}
    </span>
  );
}

function TopBar({ ctx, children }: { ctx: TableCtx; children?: ReactNode }) {
  const { prefs, update } = useReadingPrefs();
  const showScenePill = ctx.leftCollapsed || ctx.narrow || ctx.leftPanel !== "scene";
  const leftHasUnread = ctx.leftPanels.some((key) => Boolean(ctx.unread[key]));
  const rightHasUnread = ctx.rightPanels.some((key) => Boolean(ctx.unread[key]));

  const themePresets = useMemo(
    () => ctx.themePresets.map((preset) => ({ id: preset.id, name: preset.name, accentColor: preset.colors.accent })),
    [ctx.themePresets],
  );

  return (
    <TableTopBar
      back={<BackLink ctx={ctx} compact={ctx.narrow} />}
      title={ctx.game.title}
      sceneTitle={showScenePill && ctx.game.scene_title ? ctx.game.scene_title : undefined}
      center={children ?? <StoryViewSwitch ctx={ctx} />}
      status={<ConnectionBadge ctx={ctx} />}
      onOpenSeats={!ctx.isGuest ? ctx.onOpenSeats : undefined}
      wings={!ctx.narrow ? {
        leftOpen: !ctx.leftCollapsed,
        leftUnread: leftHasUnread,
        leftUnreadPrivate: Boolean(ctx.unread.archive) && ctx.unreadWhisper,
        onToggleLeft: ctx.onToggleLeft,
        showRight: !ctx.compact,
        rightOpen: !ctx.rightCollapsed,
        rightUnread: rightHasUnread,
        rightUnreadPrivate: Boolean(ctx.unread.messages && ctx.unreadWhisper) || Boolean(ctx.unread.note),
        onToggleRight: ctx.onToggleRight,
      } : undefined}
      optionsMenu={(
        <TableOptionsMenu
          themeId={ctx.theme.id}
          themeName={ctx.theme.name}
          themeAccentColor={ctx.theme.colors.accent}
          themePresets={themePresets}
          onSelectThemePreset={ctx.onSelectThemePreset}
          onSelectCustomColor={ctx.onSelectCustomColor}
          readSize={prefs.readSize}
          onChangeReadSize={(readSize) => { update({ readSize }); }}
          footerAction={!ctx.isGuest && ctx.game.gm ? { label: "调用记录", icon: "archive", onClick: ctx.onTraces } : undefined}
        />
      )}
      trailing={ctx.compact ? <SheetButtons ctx={ctx} /> : undefined}
    />
  );
}

/** Left read-only reference wing (scene log, character sheet, clues, module book, archive, ended index). */
function LeftWing({ ctx }: { ctx: TableCtx }) {
  if (ctx.narrow) return null;

  return (
    <aside
      className={`fs-col fs-col--side${ctx.leftCollapsed ? " is-collapsed" : ""}`}
      aria-label="只读资料与场记"
      aria-hidden={ctx.leftCollapsed || undefined}
      inert={ctx.leftCollapsed || undefined}
    >
      <Tabs
        panel
        value={ctx.leftPanel}
        items={ctx.leftPanels.map((key) => ({ key, label: tabContent(ctx, key) }))}
        onChange={ctx.openLeft}
      >
        <WingPanelBody ctx={ctx} page={ctx.leftPanel} />
      </Tabs>
    </aside>
  );
}

/** Right interactive wing (GM desk, messaging, notebooks, table talk). */
function RightWing({ ctx }: { ctx: TableCtx }) {
  if (ctx.compact) return null;

  return (
    <aside
      className={`fs-col fs-col--aside${ctx.rightCollapsed ? " is-collapsed" : ""}`}
      aria-label="互动与记录"
      aria-hidden={ctx.rightCollapsed || undefined}
      inert={ctx.rightCollapsed || undefined}
    >
      <Tabs
        panel
        value={ctx.rightPanel}
        items={ctx.rightPanels.map((key) => ({ key, label: tabContent(ctx, key) }))}
        onChange={ctx.openRight}
      >
        <WingPanelBody ctx={ctx} page={ctx.rightPanel} />
      </Tabs>
    </aside>
  );
}

/** Use the same reference and interactive panels in the narrow-viewport drawer. */
function SheetDrawer({ ctx }: { ctx: TableCtx }) {
  const sheet = ctx.sheet;

  if (!sheet) return null;

  return (
    <Drawer open side="right" title="这一局的资料" closeLabel="关闭资料" onClose={ctx.closeSheet}>
      <Tabs
        panel
        value={sheet}
        items={sheetKeys(ctx).map((key) => ({ key, label: tabContent(ctx, key) }))}
        onChange={ctx.openSheet}
      >
        <WingPanelBody ctx={ctx} page={sheet} />
      </Tabs>
    </Drawer>
  );
}

/** Unified dock hosting the seamless script-aligned composer or framed playback/status surfaces. */
function UnifiedDock({
  ctx,
  phone = false,
  onJumpToSummary,
}: {
  ctx: TableCtx;
  phone?: boolean;
  onJumpToSummary: () => void;
}) {
  const live = !ctx.showEnded;
  const hideComposerForRoll = phone && ctx.rollMine;

  return (
    <TableDockCard
      ended={ctx.showEnded}
      myTurn={live && ctx.myTurn}
      rollMine={live && ctx.rollMine}
      playbackMode={live && Boolean(ctx.dockPlaybackCard)}
      errorStrip={ctx.dockErrorStrip}
      notice={ctx.dockNotice}
      playbackCard={ctx.dockPlaybackCard}
      rollPrompt={ctx.rollPrompt}
      composer={!hideComposerForRoll ? ctx.composer : undefined}
      statusCard={ctx.dockStatusCard}
      endedStrip={ctx.showEnded ? (
        <EndedDockBar
          game={ctx.game}
          onJumpToSummary={onJumpToSummary}
        />
      ) : undefined}
    />
  );
}

// Table layouts

/** Desktop transcript framed by resizable left read-only wing and right interactive wing. */
function ColumnsLayout({ ctx }: { ctx: TableCtx }) {
  const immersive = ctx.storyView === "immersive";
  const mainRef = useRef<HTMLElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const dockRef = useRef<HTMLDivElement>(null);
  const tableRef = useRef<HTMLDivElement>(null);
  const follow = useTableFollow(ctx, scroller);
  useTableDockMetrics({ host: mainRef, scroller, dock: dockRef, dockHidden: follow.away });
  const [containerWidth, setContainerWidth] = useState(0);
  const [resizing, setResizing] = useState(false);

  useEffect(() => {
    const el = tableRef.current;

    if (!el) return;
    setContainerWidth(el.clientWidth);

    const observer = new ResizeObserver((entries) => {
      const width = entries.at(0)?.contentRect.width ?? el.clientWidth;

      if (width > 0) setContainerWidth(Math.round(width));
    });

    observer.observe(el);

    return () => { observer.disconnect(); };
  }, []);

  const leftVisible = !ctx.narrow && !ctx.leftCollapsed;
  const rightVisible = !ctx.compact && !ctx.rightCollapsed;

  const rendered = resolveTableWidths(
    { leftWidth: ctx.leftWidth, rightWidth: ctx.rightWidth },
    { containerWidth, leftVisible, rightVisible },
  );

  const leftMax = clampWingWidth(
    "left",
    TABLE_WING_LIMITS.left.max,
    containerWidth > 0 ? containerWidth : undefined,
    rightVisible ? rendered.rightWidth : 0,
  );

  const rightMax = clampWingWidth(
    "right",
    TABLE_WING_LIMITS.right.max,
    containerWidth > 0 ? containerWidth : undefined,
    leftVisible ? rendered.leftWidth : 0,
  );

  const tableClass = [
    "fs-table",
    "fs-table--columns",
    resizing ? "is-resizing" : undefined,
    !ctx.narrow && ctx.leftCollapsed ? "is-left-collapsed" : undefined,
    !ctx.compact && ctx.rightCollapsed ? "is-right-collapsed" : undefined,
  ].filter(Boolean).join(" ");

  const tableStyle: TableGridStyle = {
    "--table-left": `${String(rendered.leftWidth)}px`,
    "--table-right": `${String(rendered.rightWidth)}px`,
  };

  const frame = tableVisualFrame(ctx);

  return (
    <div className="fs-table-shell">
      <TopBar ctx={ctx} />
      <div ref={tableRef} className={tableClass} style={tableStyle}>
        <LeftWing ctx={ctx} />
        <section ref={mainRef} className={`fs-col fs-col--main${immersive ? " fs-story--immersive" : ""}`} aria-label="故事">
          {immersive ? <ImmersiveStage {...frame} /> : <SceneBackdrop image={frame.scene} />}
          {!immersive ? <StandingPortrait speaker={frame.speaker} /> : null}
          {leftVisible ? (
            <WingResizeHandle
              side="left"
              value={rendered.leftWidth}
              min={TABLE_WING_LIMITS.left.min}
              max={leftMax}
              label="调整左栏宽度"
              onChange={ctx.onChangeLeftWidth}
              onCommit={ctx.onCommitLeftWidth}
              onReset={ctx.onResetLeftWidth}
              onDraggingChange={setResizing}
            />
          ) : null}
          {rightVisible ? (
            <WingResizeHandle
              side="right"
              value={rendered.rightWidth}
              min={TABLE_WING_LIMITS.right.min}
              max={rightMax}
              label="调整右栏宽度"
              onChange={ctx.onChangeRightWidth}
              onCommit={ctx.onCommitRightWidth}
              onReset={ctx.onResetRightWidth}
              onDraggingChange={setResizing}
            />
          ) : null}
          <div ref={scroller} className="fs-read" role="region" aria-label={immersive ? "此刻的故事" : "这一局的记录"} tabIndex={0} onClick={ctx.playback.onFeedClick}>
            <div className="fs-read__col table-feed" aria-live="polite">
              <Feed ctx={ctx} />
            </div>
          </div>
          <div
            ref={dockRef}
            className={`fs-dock${follow.away && !immersive ? " is-away" : ""}`}
            aria-hidden={(!immersive && follow.away) || undefined}
            inert={(!immersive && follow.away) || undefined}
          >
            <div className="fs-dock__col">
              <UnifiedDock ctx={ctx} onJumpToSummary={follow.jumpToLatest} />
            </div>
          </div>
          {!immersive ? <DockFollow ctx={ctx} follow={follow} /> : null}
        </section>
        <RightWing ctx={ctx} />
      </div>
    </div>
  );
}

export function TableLayout({ ctx }: { ctx: TableCtx }) {
  return <><ColumnsLayout ctx={ctx} />{ctx.compact && <SheetDrawer ctx={ctx} />}</>;
}

/** Mobile table with transcript, unified dock, and slimmed reference drawers. */
export function PhoneLayout({ ctx }: { ctx: TableCtx }) {
  const immersive = ctx.storyView === "immersive";
  const stageRef = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const dockRef = useRef<HTMLDivElement>(null);
  const follow = useTableFollow(ctx, scroller);
  useTableDockMetrics({ host: stageRef, scroller, dock: dockRef, dockHidden: follow.away });
  const { game, sheet } = ctx;
  const bottomTabs = phoneTabKeys(ctx);
  const frame = tableVisualFrame(ctx);

  return (
    <div className="fs-phone">
      <header className="fs-phone__top">
        <BackLink ctx={ctx} large />
        <div className="fs-phone__title">
          <h1>{preventOrphanMiddleDot(game.scene_title)}</h1>
          <small>{preventOrphanMiddleDot(`${game.title} · ${statusText(game)}`)}</small>
        </div>
        <div className="fs-phone__top-actions">
          {!ctx.isGuest ? (
            <Button variant="ghost" icon size="lg" aria-label="座位与邀请" title="座位与邀请" onClick={ctx.onOpenSeats}>
              <Icon name="users" size={19} />
            </Button>
          ) : null}
          <Button variant="ghost" icon size="lg" aria-label="场景与在场人物" title="场景与在场人物" onClick={() => { ctx.openSheet("scene"); }}>
            <Icon name="bookmark" size={19} />
          </Button>
        </div>
      </header>
      <StoryViewSwitch ctx={ctx} />
      {!immersive ? <MobileSceneBanner image={frame.scene} /> : null}
      <ConnectionBadge ctx={ctx} />
      <div ref={stageRef} className={`fs-phone__stage${immersive ? " fs-story--immersive" : ""}`}>
        {immersive ? <ImmersiveStage {...frame} /> : null}
        <div ref={scroller} className="fs-phone__feed" role="region" aria-label={immersive ? "此刻的故事" : "这一局的记录"} tabIndex={0} onClick={ctx.playback.onFeedClick}>
          <div className="fs-phone__col table-feed" aria-live="polite">
            <Feed ctx={ctx} />
          </div>
        </div>
        <div
          ref={dockRef}
          className={`fs-phone__dock${follow.away && !immersive ? " is-away" : ""}`}
          aria-hidden={(!immersive && follow.away) || undefined}
          inert={(!immersive && follow.away) || undefined}
        >
          <div className="fs-phone__dock-col">
            <UnifiedDock ctx={ctx} phone onJumpToSummary={follow.jumpToLatest} />
          </div>
        </div>
        {!immersive ? <DockFollow ctx={ctx} follow={follow} /> : null}
      </div>
      <nav className="fs-tabbar" aria-label="这一局的资料">
        {bottomTabs.map((key) => {
          const unread = Boolean(ctx.unread[key]);
          const pulse = ctx.tabPulse[key];
          const privateDot = ((key === "messages" || key === "archive") && ctx.unreadWhisper) || key === "note";

          return (
            <Button
              key={key}
              variant="ghost"
              className="fs-tabbar__item"
              aria-pressed={sheet === key}
              onClick={() => { ctx.openSheet(key); }}
            >
              <Icon name={PANEL_ICONS[key]} size={19} />
              <span>{panelLabel(key, ctx.roleMode)}</span>
              {unread ? <UnreadDot privateTone={privateDot} pulseKey={pulse} /> : null}
            </Button>
          );
        })}
      </nav>
      {sheet ? (
        <Drawer open title={panelLabel(sheet, ctx.roleMode)} closeLabel="关闭" onClose={ctx.closeSheet}>
          <div className="fs-phone__sheet">
            <WingPanelBody ctx={ctx} page={sheet} />
          </div>
        </Drawer>
      ) : null}
    </div>
  );
}
