import { useGameEvents } from "@/entities/play";
import { type GameDetail, type GameEvent } from "@fireside/api-client";
import { seatNameOf, speakerOf } from "@fireside/domain";
import { useReducedMotion } from "@fireside/ui";
import {
  useRollStage,
  useStoryPlayback,
  type PlaybackSourceEvent,
  type RollStageEntry,
} from "@fireside/play-ui";
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import {
  useEarlierEvents,
  useReadingCursorCommit,
  liveDraftsReducer,
  NO_LIVE_DRAFTS,
  type PanelKey,
  storyEventAnchorId,
  type LivePlaybackEvent,
  type TablePresentation,
} from "@/widgets/table";
import { gameViewKey } from "@/shared/api/qk";

function toPlaybackEvent(
  event: GameEvent,
  seats: GameDetail["seats"],
  mySeatId: string | null,
): LivePlaybackEvent & PlaybackSourceEvent {
  return {
    id: event.id,
    kind: event.kind,
    text: event.text,
    beats: event.detail.beats,
    authorSeatId: event.author_seat_id,
    speaker: speakerOf(seats, event),
    isOwn: event.author_seat_id !== null && event.author_seat_id === mySeatId,
    raw: event,
  };
}

export function useTablePlayback(game: GameDetail, compactSheet: boolean, setSheet: (sheet: PanelKey | null) => void) {
  const events = useGameEvents(game.id, gameViewKey(game));
  const readingCursor = useReadingCursorCommit(game.id);

  const [liveDrafts, dispatchLive] = useReducer(liveDraftsReducer, NO_LIVE_DRAFTS);
  const drafts = useMemo(() => Object.values(liveDrafts.drafts), [liveDrafts.drafts]);
  const [baselineSeq] = useState(game.last_read_seq);
  const view = gameViewKey(game);
  const [highlightedEventId, setHighlightedEventId] = useState<string | null>(null);
  const highlightTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const readRequest = useRef({ view: "", seq: 0 });

  const historicalEvents = useMemo(
    () => (events.data ?? []).filter((event) => event.seq <= baselineSeq),
    [baselineSeq, events.data],
  );

  const livePlaybackEvents = useMemo(
    () => (events.data ?? [])
      .filter((event) => event.seq > baselineSeq)
      .map((event) => toPlaybackEvent(event, game.seats, game.my_seat_id)),
    [baselineSeq, events.data, game.my_seat_id, game.seats],
  );

  const handleDraftProgress = useCallback((seatId: string, shown: number) => {
    dispatchLive({ type: "progress", seatId, shown });
  }, []);

  const handleConsumeDraftProgress = useCallback((seatId: string) => {
    dispatchLive({ type: "consume", seatId });
  }, []);

  const playback = useStoryPlayback({
    liveEvents: livePlaybackEvents,
    viewKey: `${game.id}:${view}`,
    draftShownBySeat: liveDrafts.shown,
    onConsumeDraftProgress: handleConsumeDraftProgress,
  });

  const readThroughSeq = useMemo(() => {
    let latest = 0;
    const lastIndex = playback.visibleBeats.length - 1;

    for (const [index, beat] of playback.visibleBeats.entries()) {
      const eventComplete = beat.partIndex === beat.partCount - 1;
      const settled = index < lastIndex || playback.activeSettled;

      if (eventComplete && settled) latest = beat.event.raw.seq;
    }

    return latest;
  }, [playback.activeSettled, playback.visibleBeats]);

  useEffect(() => {
    if (readRequest.current.view !== view) readRequest.current = { view, seq: 0 };

    if (readThroughSeq <= game.last_read_seq || readingCursor.isPending || readRequest.current.seq === readThroughSeq) return;

    readRequest.current.seq = readThroughSeq;
    readingCursor.mutate(readThroughSeq);
  }, [game.last_read_seq, readThroughSeq, readingCursor, view]);

  const liveStageRolls = useMemo<readonly RollStageEntry[]>(() => {
    const entries: RollStageEntry[] = [];

    for (const beat of playback.visibleBeats) {
      if (beat.partIndex !== 0) continue;
      const raw = beat.event.raw;

      if (raw.kind !== "roll" || !raw.detail.roll) continue;
      entries.push({
        id: raw.id,
        roll: raw.detail.roll,
        actor: raw.detail.roll.actor || seatNameOf(game.seats, raw.author_seat_id),
        targetElementId: storyEventAnchorId(raw.id),
      });
    }

    return entries;
  }, [game.seats, playback.visibleBeats]);

  const rollStage = useRollStage({
    viewKey: `${game.id}:${view}`,
    liveRolls: liveStageRolls,
  });

  useEffect(() => () => { clearTimeout(highlightTimer.current); }, []);

  const [storyView, setStoryView] = useState<"stream" | "immersive">("stream");

  const reducedMotion = useReducedMotion();

  const jumpToEvent = useCallback((eventId: string) => {
    setStoryView("stream");
    playback.flushThrough(eventId);

    const scrollTarget = () => {
      const target = document.getElementById(storyEventAnchorId(eventId));

      if (target) {
        target.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "center" });
        setHighlightedEventId(eventId);
        clearTimeout(highlightTimer.current);
        highlightTimer.current = setTimeout(() => { setHighlightedEventId(null); }, 1500);
      }
    };

    // A history jump can switch presentation; wait until its hidden items are visible.
    requestAnimationFrame(scrollTarget);

    if (compactSheet) setSheet(null);
  }, [compactSheet, playback, reducedMotion, setSheet]);

  const earlier = useEarlierEvents(game.id, gameViewKey(game), events.data?.at(0)?.seq ?? 1);

  const presentation: TablePresentation = {
    storyView,
    onChangeStoryView: setStoryView,
    historicalEvents,
    playback,
    onDraftProgress: handleDraftProgress,
    isRollStaging: rollStage.isStaging,
    landedRollId: rollStage.landedId,
    highlightedEventId,
    onJumpToEvent: jumpToEvent,
  };

  return { presentation, dispatchLive, rollStage, events, drafts, earlier };
}
