import type { GameDetail, GameDraft, GameEvent, SeatDetail } from "@fireside/api-client";
import { paceLabels, presentSeatCount, seatNameOf } from "@fireside/domain";
import type { ModuleThemeSpec } from "@fireside/theme";
import { Button, Drawer, FollowLatestCue, PanelSection, preventOrphanMiddleDot, Tabs, TextInput, useFollowLatest } from "@fireside/ui";
import type { UseQueryResult } from "@tanstack/react-query";
import { useRef, useState, type ReactNode, type RefObject } from "react";
import { Link } from "react-router";
import { APP_MODULES } from "../../shared/modules";
import { Icon } from "../../shared/ui/Icon";
import { QueryState } from "../../shared/ui/QueryState";
import { CastList } from "./CastList";
import { GmWaiting } from "./GmWaiting";
import { asideIcon, asideLabel, isPanelKey, PANEL_LABELS, type AsideKey, type PanelKey } from "./panels";
import { PanelBody } from "./panelBody";
import { MobileSceneBanner, SceneBackdrop, StandingPortrait } from "./SceneArt";
import { DraftLine, EventLine } from "./StoryFeed";
import { activeSpeakerAt, sceneImageAt } from "./tableVisuals";



export interface TableCtx {
  game: GameDetail;
  isGuest: boolean;
  /** Collapse the right sidebar below 1100px. */
  compact: boolean;
  /** Collapse the scene and cast sidebar below 900px. */
  narrow: boolean;
  panels: PanelKey[];
  /** Selected reference tab. */
  panel: PanelKey;
  open: (key: PanelKey) => void;
  /** The active drawer page, or null while closed. */
  sheet: AsideKey | null;
  openSheet: (key: AsideKey) => void;
  closeSheet: () => void;
  unread: Partial<Record<PanelKey, boolean>>;
  me: SeatDetail | null;
  seen: ReadonlySet<string>;
  connection: string;
  onTraces: () => void;
  events: UseQueryResult<GameEvent[]>;
  drafts: GameDraft[];
  thinking: string | null;
  earlier: { available: boolean; load: { isPending: boolean; mutate: () => void } };
  rollPrompt: ReactNode;
  turnStatus: ReactNode;
  composer: ReactNode;
  theme: ModuleThemeSpec;
  themePresets: readonly ModuleThemeSpec[];
  onSelectThemePreset: (presetId: string) => void;
  onSelectCustomColor: (hex: string) => void;
}

const statusText = (game: GameDetail) => game.status === "active" ? paceLabels[game.pace] : "已结束";

function UnreadDot({ whisper }: { whisper: boolean }) {
  return <span className={whisper ? "fs-dot fs-dot--private" : "fs-dot"}><span className="fs-sr">，有新内容</span></span>;
}

function asideTab(ctx: TableCtx, key: AsideKey): ReactNode {
  return <>{asideLabel(key)}{isPanelKey(key) && ctx.unread[key] ? <UnreadDot whisper={key === "whispers"} /> : null}</>;
}

/** Available drawer pages for the current viewport. */
function sheetKeys(ctx: TableCtx): AsideKey[] {
  const keys: AsideKey[] = [];

  if (ctx.narrow) keys.push("scene");

  return [...keys, ...ctx.panels];
}

// Transcript

/** Show existing history immediately. Follow new content while the reader is at the end. */
function FeedLines({ ctx, events }: { ctx: TableCtx; events: GameEvent[] }) {
  const { game, drafts, thinking } = ctx;
  const [opened] = useState(() => events.at(-1)?.seq ?? 0);
  const [shown, setShown] = useState<Record<string, number>>({});

  return <>
    {ctx.earlier.available ? <div className="fs-feed__earlier"><Button variant="ghost" size="sm" loading={ctx.earlier.load.isPending} onClick={() => { ctx.earlier.load.mutate(); }}>查看更早的记录</Button></div> : null}
    {events.map((event, index) => {
      const fresh = event.seq > opened && event.author_seat_id !== game.my_seat_id;

      return <EventLine key={event.id} event={event} liveCheck={event.kind === "roll" && event.seq > opened && event.seq === events.at(-1)?.seq} previous={events[index - 1]} seats={game.seats} images={game.images} mine={game.my_seat_id} from={fresh ? shown[event.author_seat_id ?? ""] ?? 0 : undefined} />;
    })}
    {drafts.map((draft) => <DraftLine key={`${draft.seat_id}:${draft.field}`} draft={draft} seats={game.seats} images={game.images} onProgress={(next) => { setShown((previous) => previous[draft.seat_id] === next ? previous : { ...previous, [draft.seat_id]: next }); }} />)}
    {thinking && !drafts.some((draft) => draft.seat_id === thinking) ? <GmWaiting name={seatNameOf(game.seats, thinking)} gm={game.seats.find((seat) => seat.id === thinking)?.role === "gm"} /> : null}
  </>;
}

function Feed({ ctx }: { ctx: TableCtx }) {
  return <QueryState q={ctx.events}>{(events) => <FeedLines ctx={ctx} events={events} />}</QueryState>;
}

type TableFollow = ReturnType<typeof useFollowLatest>;

function useTableFollow(ctx: TableCtx, scroller: RefObject<HTMLElement | null>) {
  const itemPulse = ctx.events.data?.at(-1)?.seq ?? 0;
  const draftPulse = ctx.drafts.reduce((sum, draft) => sum + draft.text.length, 0);

  return useFollowLatest({
    container: scroller,
    active: ctx.drafts.length > 0 || Boolean(ctx.thinking),
    pulse: itemPulse + draftPulse + (ctx.thinking ? 1 : 0) + (ctx.game.pending_roll ? 1 : 0),
    itemPulse,
    viewKey: ctx.game.id,
  });
}

function DockFollow({ ctx, follow }: { ctx: TableCtx; follow: TableFollow }) {
  const mine = ctx.game.my_seat_id;
  const attention = Boolean(mine && (ctx.game.pending_roll?.seat_id === mine || ctx.game.pending_speakers.includes(mine)));

  return <FollowLatestCue away={follow.away} unread={follow.unread} attention={attention} className="fs-latest-cue--dock" onJump={follow.jumpToLatest} />;
}

function SceneInfo({ ctx }: { ctx: TableCtx }) {
  const { game } = ctx;

  return (
    <div className="fs-col__pad table-panel-stack">
      <div className="fs-scene">
        <p className="fs-scene__eyebrow">{statusText(game)}</p>
        <h2 className="fs-scene__title">{preventOrphanMiddleDot(game.scene_title)}</h2>
        {game.scene_time ? <p className="fs-scene__meta">{game.scene_time}</p> : null}
      </div>
      <PanelSection title="在场" meta={presentSeatCount(game.seats)}>
        <CastList game={game} thinking={ctx.thinking} />
      </PanelSection>
    </div>
  );
}

/** An individual scene, transcript or reference page. */
function AsideBody({ ctx, page }: { ctx: TableCtx; page: AsideKey }) {
  if (page === "scene") return <SceneInfo ctx={ctx} />;

  return <div className="fs-col__pad"><PanelBody panel={page} game={ctx.game} me={ctx.me} seen={ctx.seen} /></div>;
}

/** Invited guests stay at their table. Owners may return to the library. */
function BackLink({ ctx, large = false }: { ctx: TableCtx; large?: boolean }) {
  if (ctx.isGuest) return <span className="fs-topbar__brand" aria-hidden="true"><Icon name="flame" size={20} /></span>;
  const label = `返回${APP_MODULES.home.label}`;

  return <Link className={`fs-btn fs-btn--ghost fs-btn--icon${large ? " fs-btn--lg" : ""}`} to={APP_MODULES.home.to} aria-label={label} title={label}><Icon name="back" size={20} /></Link>;
}

function ConnectionBadge({ ctx }: { ctx: TableCtx }) {
  if (ctx.connection === "open") return null;

  return <span className="fs-chip fs-chip--warn" role="status">{ctx.connection === "connecting" ? "正在连接…" : "连接中断，正在重连…"}</span>;
}

/** Open a sidebar page in the drawer on narrower viewports. */
function SheetButtons({ ctx }: { ctx: TableCtx }) {
  return <span className="fs-topbar__sheets" role="group" aria-label="这一局的资料">{sheetKeys(ctx).map((key) => {
    const unread = isPanelKey(key) && Boolean(ctx.unread[key]);
    const label = asideLabel(key);

    return <Button key={key} variant="ghost" icon aria-label={unread ? `${label}，有新内容` : label} title={label} aria-pressed={ctx.sheet === key} onClick={() => { ctx.openSheet(key); }}>
      <Icon name={asideIcon(key)} size={20} />{unread ? <UnreadDot whisper={key === "whispers"} /> : null}
    </Button>;
  })}</span>;
}

function TopBar({ ctx, children }: { ctx: TableCtx; children?: ReactNode }) {
  const [themeOpen, setThemeOpen] = useState(false);

  return <header className="fs-topbar">
    <BackLink ctx={ctx} />
    <h1 className="fs-topbar__title">{ctx.game.title}</h1>
    {children}
    <span className="fs-topbar__end">
      <ConnectionBadge ctx={ctx} />
      {!ctx.isGuest && ctx.game.gm ? <Button variant="ghost" icon aria-label="调用记录" title="调用记录" onClick={ctx.onTraces}><Icon name="archive" size={18} /></Button> : null}
      <span className="fs-topbar__theme-wrap">
        <Button size="sm" variant="ghost" className="fs-topbar__theme-btn" aria-expanded={themeOpen} title="切换全局主题色" onClick={() => { setThemeOpen((open) => !open); }}>
          <Icon name="palette" size={15} />
          <span>{ctx.theme.name}</span>
        </Button>
        {themeOpen ? (
          <div className="fs-theme-popover" role="region" aria-label="切换全局主题色">
            {ctx.themePresets.map((preset) => (
              <Button
                key={preset.id}
                variant="ghost"
                className="fs-swatch-dot"
                style={{ backgroundColor: preset.colors.accent }}
                title={preset.name}
                aria-label={preset.name}
                aria-pressed={ctx.theme.id === preset.id}
                onClick={() => { ctx.onSelectThemePreset(preset.id); }}
              />
            ))}
            <TextInput
              type="color"
              className="fs-popover-color"
              value={ctx.theme.colors.accent}
              title="自定义主题色"
              aria-label="自定义主题色"
              onChange={ctx.onSelectCustomColor}
            />
          </div>
        ) : null}
      </span>
      {ctx.compact ? <SheetButtons ctx={ctx} /> : null}
    </span>
  </header>;
}

/** Scene and cast sidebar */
function SceneSide({ ctx }: { ctx: TableCtx }) {
  if (ctx.narrow) return null;

  return <aside className="fs-col fs-col--side" aria-label="场景与在场人物"><div className="fs-col__scroll"><SceneInfo ctx={ctx} /></div></aside>;
}

/** Reference tabs */
function Aside({ ctx }: { ctx: TableCtx }) {
  if (ctx.compact) return null;

  return <aside className="fs-col fs-col--aside" aria-label="这一局的资料">
    <Tabs panel value={ctx.panel} items={ctx.panels.map(key => ({ key, label: asideTab(ctx, key) }))} onChange={ctx.open}>
      <AsideBody ctx={ctx} page={ctx.panel} />
    </Tabs>
  </aside>;
}

/** Use the same reference pages in the mobile drawer. */
function SheetDrawer({ ctx }: { ctx: TableCtx }) {
  const sheet = ctx.sheet;

  if (!sheet) return null;

  return <Drawer open side="right" title="这一局的资料" closeLabel="关闭资料" onClose={ctx.closeSheet}>
    <Tabs panel value={sheet} items={sheetKeys(ctx).map((key) => ({ key, label: asideTab(ctx, key) }))} onChange={ctx.openSheet}>
      <AsideBody ctx={ctx} page={sheet} />
    </Tabs>
  </Drawer>;
}

// Table layouts

/** Desktop transcript with scene and reference sidebars. */
function ColumnsLayout({ ctx }: { ctx: TableCtx }) {
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useTableFollow(ctx, scroller);
  const storyEvents = ctx.events.data ?? [];
  const sceneImage = sceneImageAt(ctx.game, storyEvents);
  const activeSpeaker = activeSpeakerAt(ctx.game, storyEvents, ctx.drafts);

  return <div className="fs-table fs-table--columns">
    <SceneSide ctx={ctx} />
    <section className="fs-col fs-col--main" aria-label="故事">
      <SceneBackdrop image={sceneImage} />
      <StandingPortrait speaker={activeSpeaker} />
      <TopBar ctx={ctx} />
      <div ref={scroller} className="fs-read" role="region" aria-label="这一局的记录" tabIndex={-1}><div className="fs-read__col table-feed" aria-live="polite"><Feed ctx={ctx} /></div></div>
      <div className="fs-dock"><DockFollow ctx={ctx} follow={follow} /><div className="fs-dock__col">{ctx.rollPrompt}{ctx.turnStatus}{ctx.composer}</div></div>
    </section>
    <Aside ctx={ctx} />
  </div>;
}

export function TableLayout({ ctx }: { ctx: TableCtx }) {
  return <><ColumnsLayout ctx={ctx} />{ctx.compact && <SheetDrawer ctx={ctx} />}</>;
}


/** Mobile table with transcript, composer and reference drawers. */
export function PhoneLayout({ ctx }: { ctx: TableCtx }) {
  const scroller = useRef<HTMLDivElement>(null);
  const follow = useTableFollow(ctx, scroller);
  const { game, sheet } = ctx;
  const sceneImage = sceneImageAt(game, ctx.events.data ?? []);

  return <div className="fs-phone">
    <header className="fs-phone__top">
      <BackLink ctx={ctx} large />
      <div className="fs-phone__title"><h1>{preventOrphanMiddleDot(game.scene_title)}</h1><small>{preventOrphanMiddleDot(`${game.title} · ${statusText(game)}`)}</small></div>
      <Button variant="ghost" icon size="lg" aria-label="场景与在场人物" title="场景与在场人物" onClick={() => { ctx.openSheet("scene"); }}><Icon name="users" size={20} /></Button>
    </header>
    <MobileSceneBanner image={sceneImage} />
    <ConnectionBadge ctx={ctx} />
    <div ref={scroller} className="fs-phone__feed" role="region" aria-label="这一局的记录" tabIndex={-1}><div className="fs-phone__col table-feed" aria-live="polite"><Feed ctx={ctx} /></div></div>
    <div className="fs-phone__dock"><DockFollow ctx={ctx} follow={follow} />{ctx.rollPrompt}{ctx.turnStatus}{ctx.composer}</div>
    <nav className="fs-tabbar" aria-label="这一局的资料">{ctx.panels.map((key) => <Button key={key} variant="ghost" className="fs-tabbar__item" aria-pressed={sheet === key} onClick={() => { ctx.openSheet(key); }}>
      <Icon name={asideIcon(key)} size={20} /><span>{PANEL_LABELS[key]}</span>{ctx.unread[key] ? <UnreadDot whisper={key === "whispers"} /> : null}
    </Button>)}</nav>
    {sheet ? <Drawer open title={asideLabel(sheet)} closeLabel="关闭" onClose={ctx.closeSheet}><div className="fs-phone__sheet"><AsideBody ctx={ctx} page={sheet} /></div></Drawer> : null}
  </div>;
}
