import { useTableData, useTablePresentation, useTableActions } from "./tableContexts";
import type { GameDetail } from "@fireside/api-client";
import { seatNameOf, workingLabel } from "@fireside/domain";
import { Button, FollowLatestCue, useFollowLatest, Icon } from "@fireside/ui";
import {
  groupStateRuns, TableStoryFrame, ImmersiveStage,
  TableDockCard,
  ThinkingCue,
  useTableDockMetrics,
} from "@fireside/play-ui";
import { useMemo, useRef, type ReactNode, type RefObject } from "react";
import { gameViewKey } from "@/shared/api/qk";
import { QueryState } from "@/entities/queries";
import { EndedDockBar, EndedSummary } from "./EndedSummary";
import { stageImageUrl } from "@/entities/media";
import { immersiveFocus, isFocus, offStage, type ImmersiveFocus } from "./immersiveStory";
import { SceneBackdrop, StandingPortrait } from "./SceneArt";
import { EventLine, GameDraftLine, StateRunLine } from "./StoryFeed";
import { sceneHeadingOf } from "./tableIndex";
import { activeSpeakerAt, sceneImageAt } from "./tableVisuals";
import { useStoryPresentation } from "./useStoryPresentation";

/** The feed cue for the AI step in flight, worded like the dock; arriving text replaces it with the draft itself. */
function thinkingLabel(game: GameDetail, seatId: string): string {
  const role = game.seats.find((seat) => seat.id === seatId)?.role ?? "player";

  return workingLabel({ role, name: seatNameOf(game.seats, seatId) }, game.working_phase);
}

// Transcript

/** Show existing history immediately and play live arrivals serially beat-by-beat. */
function FeedLines({ focus }: { focus: ImmersiveFocus }) {
  const data = useTableData();
  const presentation = useTablePresentation();
  const { game, drafts, thinking } = data;
  const { historicalEvents, playback, highlightedEventId, onDraftProgress } = presentation;
  const canInspectPrivate = Boolean(game.gm);
  const immersive = presentation.storyView === "immersive";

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
      {data.earlier.available ? (
        <div className="fs-feed__earlier">
          <Button variant="ghost" size="sm" loading={data.earlier.load.isPending} onClick={() => { data.earlier.load.mutate(); }}>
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
            hidden={immersive && offStage(focus, event)}
            current={immersive && isFocus(focus, event)}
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
            stagingRoll={event.kind === "roll" && presentation.isRollStaging(event.id)}
            landedRoll={event.kind === "roll" && presentation.landedRollId === event.id}
            canInspectPrivate={canInspectPrivate}
            highlighted={beat.partIndex === 0 && highlightedEventId === event.id}
            hidden={immersive && offStage(focus, event, beat.beatId)}
            current={immersive && isFocus(focus, event, beat.beatId)}
          />
        );
      })}
      {showFutureLiveIndicators ? (
        <>
          {drafts.map((draft) => (
            <GameDraftLine
              key={`${draft.seat_id}:${String(draft.part)}`}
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
            <EndedSummary game={game} isGuest={data.isGuest} />
          ) : null}
        </>
      ) : null}
    </>
  );
}

function useTableVisualFrame(focus: ImmersiveFocus, historySeq?: number) {
  const data = useTableData();
  const presentation = useTablePresentation();
  const events = data.events.data ?? [];
  const cursor = historySeq ?? (presentation.playback.hasLocalWork ? focus.cursorSeq : undefined);
  const sceneEvent = cursor === undefined ? undefined : [...events].reverse().find((event) => event.kind === "scene" && event.seq <= cursor);
  const heading = sceneEvent ? sceneHeadingOf(sceneEvent) : undefined;

  return {
    scene: sceneImageAt(data.game, events, cursor),
    speaker: activeSpeakerAt(data.game, events, data.drafts, cursor),
    title: cursor === undefined ? data.game.scene_title : (heading?.title ?? ""),
    time: cursor === undefined ? data.game.scene_time : (heading?.meta ?? ""),
  };
}

type TableFollow = ReturnType<typeof useFollowLatest>;

function useTableFollow(scroller: RefObject<HTMLElement | null>) {
  const data = useTableData();
  const presentation = useTablePresentation();
  const releasedLastSeq = presentation.playback.visibleBeats.at(-1)?.event.raw.seq ?? presentation.historicalEvents.at(-1)?.seq ?? 0;
  const visibleBeatCount = presentation.playback.visibleBeats.length;
  const draftPulse = !presentation.playback.hasLocalWork ? data.drafts.reduce((sum, draft) => sum + draft.text.length, 0) : 0;
  const endedPulse = !presentation.playback.hasLocalWork && data.game.status === "ended" ? 1 : 0;
  const itemPulse = releasedLastSeq + endedPulse;

  return useFollowLatest({
    container: scroller,
    suspended: presentation.storyView === "immersive",
    active: !presentation.playback.activeSettled || (!presentation.playback.hasLocalWork && (data.drafts.length > 0 || Boolean(data.thinking))),
    pulse: itemPulse + visibleBeatCount + draftPulse + (!presentation.playback.hasLocalWork && data.thinking ? 1 : 0) + (data.game.pending_roll ? 1 : 0),
    itemPulse,
    viewKey: `${data.game.id}:${gameViewKey(data.game)}`,
  });
}

function DockFollow({ follow }: { follow: TableFollow }) {
  const data = useTableData();
  const presentation = useTablePresentation();
  const actions = useTableActions();
  const mine = data.game.my_seat_id;
  const attention = Boolean(!actions.showEnded && mine && (data.game.pending_roll?.seat_id === mine || data.game.pending_speakers.includes(mine)));

  return (
    <FollowLatestCue
      away={follow.away}
      unread={follow.unread}
      attention={attention}
      className="fs-latest-cue--dock"
      onJump={() => {
        presentation.playback.flushLatest();
        follow.jumpToLatest();
      }}
    />
  );
}

/** Unified dock hosting the seamless script-aligned composer or framed playback/status surfaces. */
function UnifiedDock({
  phone = false,
  onJumpToSummary,
}: {
  phone?: boolean;
  onJumpToSummary: () => void;
}) {
  const data = useTableData();
  const actions = useTableActions();
  const live = !actions.showEnded;
  const hideComposerForRoll = phone && actions.rollMine;

  return (
    <TableDockCard
      ended={actions.showEnded}
      myTurn={live && actions.myTurn}
      rollMine={live && actions.rollMine}
      playbackMode={live && Boolean(actions.dockPlaybackCard)}
      errorStrip={actions.dockErrorStrip}
      notice={actions.dockNotice}
      playbackCard={actions.dockPlaybackCard}
      rollPrompt={actions.rollPrompt}
      composer={!hideComposerForRoll ? actions.composer : undefined}
      statusCard={actions.dockStatusCard}
      endedStrip={actions.showEnded ? (
        <EndedDockBar
          game={data.game}
          onJumpToSummary={onJumpToSummary}
        />
      ) : undefined}
    />
  );
}

// Table layouts

/** Both layouts keep the backdrop, transcript, playback controller and composer mounted together. */
export function StorySurface({ phone = false, children }: { phone?: boolean; children?: ReactNode }) {
  const data = useTableData();
  const presentation = useTablePresentation();
  const immersive = presentation.storyView === "immersive";
  const dock = useRef<HTMLDivElement>(null);
  const focus = immersiveFocus(presentation.historicalEvents, presentation.playback.visibleBeats);

  const { host, scroller, historySeq, switchView } = useStoryPresentation(
    presentation.storyView, presentation.onChangeStoryView, `${data.game.id}:${gameViewKey(data.game)}`, focus.beatId ?? focus.event?.id,
  );

  const frame = useTableVisualFrame(focus, historySeq);
  const follow = useTableFollow(scroller);
  useTableDockMetrics({ host, scroller, dock, dockHidden: immersive || follow.away });
  const hideDock = !immersive && follow.away;

  return (
    <TableStoryFrame host={host} scroller={scroller} dockRef={dock} phone={phone} view={presentation.storyView} away={hideDock}
      onFeedClick={presentation.playback.onFeedClick}
      art={<>
        <SceneBackdrop image={frame.scene} />
        {immersive ? <ImmersiveStage speaker={frame.speaker ? { src: stageImageUrl(frame.speaker.image, true), name: frame.speaker.name } : null}
          title={frame.title} time={frame.time} onBack={switchView} /> : !phone && <StandingPortrait speaker={frame.speaker} />}
        {children}
      </>}
      dock={<UnifiedDock phone={phone} onJumpToSummary={follow.jumpToLatest} />}
      cue={!immersive && <DockFollow follow={follow} />}>
      <QueryState q={data.events}>{() => <FeedLines focus={focus} />}</QueryState>
      {!immersive && <Button variant="ghost" size="sm" className="fs-story-enter" onClick={switchView} title="在记录末尾继续下滚，或按 Page Down">
        进入沉浸视图 <Icon name="down" size={16} />
      </Button>}
    </TableStoryFrame>
  );
}
