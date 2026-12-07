import type { GameDetail, GameDraft, GameEvent, GameWorking } from "@fireside/api-client";
import { isApiError } from "@fireside/api-client";
import { isPrivateEvent, resolveTableDock, revealsFor, seatNameOf, speakerOf } from "@fireside/domain";
import {
  Button,
  Dialog,
  RollStageOverlay,
  TABLE_BREAKPOINTS,
  TableDockStatus,
  TablePlaybackCard,
  TablePlaybackNotice,
  ThemeScope,
  useReducedMotion,
  useRollStage,
  useStoryPlayback,
  type PlaybackSourceEvent,
  type RollStageEntry,
} from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Navigate, useParams } from "react-router";
import { useGame, useGameEvents, useSeatReveals } from "../entities/play";
import { useEarlierEvents, useGameAction, useReadingCursorCommit } from "../features/table/api";
import { GmComposer, PlayerComposer, RollPrompt } from "../features/table/Composer";
import type { MessageSubTab } from "../features/table/MessagesPanel";
import {
  isLeftPanelKey,
  isRightPanelKey,
  leftPanelsFor,
  rightPanelsFor,
  roleModeOf,
  shouldDefaultCollapseRight,
  type LeftPanelKey,
  type PanelKey,
  type RightPanelKey,
} from "../features/table/panels";
import { SeatsPanel } from "../features/table/SeatsPanel";
import { storyEventAnchorId } from "../features/table/tableIndex";
import {
  readTableLayoutPrefs,
  TABLE_WING_LIMITS,
  writeTableLayoutPrefs,
} from "../features/table/tableLayoutPrefs";
import { PhoneLayout, TableLayout, type LivePlaybackEvent, type TableCtx } from "../features/table/TableLayouts";
import { useIsPhone } from "../features/table/useIsPhone";
import { useGuestSession } from "../shared/api/client";
import { gameViewKey, qk } from "../shared/api/qk";
import { useGameStream } from "../shared/api/realtime";
import { errorText } from "../shared/i18n/errors";
import { useAppTheme } from "../shared/appTheme";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import { useMediaQuery } from "../shared/ui/useMediaQuery";
import { TraceList } from "../widgets/agentTraces/AgentTraceViews";
import "../shared/play.css";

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

function Table({ game, isGuest }: { game: GameDetail; isGuest: boolean }) {
  const qc = useQueryClient();
  const events = useGameEvents(game.id, gameViewKey(game));
  const isPhone = useIsPhone();
  const compact = useMediaQuery(TABLE_BREAKPOINTS.compact);
  const narrow = useMediaQuery(TABLE_BREAKPOINTS.narrow);
  const reducedMotion = useReducedMotion();
  const roleMode = roleModeOf(game);
  const leftPanels = leftPanelsFor(game);
  const rightPanels = rightPanelsFor(game);
  const tableTheme = useAppTheme();
  const resume = useGameAction<undefined>(game.id, "continue", () => ({}));
  const pass = useGameAction<undefined>(game.id, "pass", () => ({}));
  const readingCursor = useReadingCursorCommit(game.id);

  const [savedLayout] = useState(() => readTableLayoutPrefs(game.id));
  const [chosenLeft, setChosenLeft] = useState<LeftPanelKey | null>(null);
  const [chosenRight, setChosenRight] = useState<RightPanelKey | null>(null);
  const [leftCollapsedPref, setLeftCollapsedPref] = useState<boolean | undefined>(() => savedLayout.leftCollapsed);
  const [rightCollapsedPref, setRightCollapsedPref] = useState<boolean | undefined>(() => savedLayout.rightCollapsed);
  const [leftCollapsed, setLeftCollapsed] = useState(() => savedLayout.leftCollapsed ?? false);
  const [rightCollapsed, setRightCollapsed] = useState(() => savedLayout.rightCollapsed ?? shouldDefaultCollapseRight(game));
  const [leftWidth, setLeftWidth] = useState(() => savedLayout.leftWidth);
  const [rightWidth, setRightWidth] = useState(() => savedLayout.rightWidth);
  const [statusView, setStatusView] = useState(game.status);
  const [composerFocused, setComposerFocused] = useState(false);
  const [hasComposerDraft, setHasComposerDraft] = useState(false);
  const [storyView, setStoryView] = useState<"stream" | "immersive">("stream");

  // Switch the left wing to the chronicle index and collapse the write wing when the game ends.
  if (statusView !== game.status) {
    setStatusView(game.status);

    if (game.status === "ended") {
      setChosenLeft("recap");
      setLeftCollapsed(false);
      setRightCollapsed(true);
    }
  }

  const leftPanel = chosenLeft && leftPanels.includes(chosenLeft) ? chosenLeft : leftPanels[0];
  const rightPanel = chosenRight && rightPanels.includes(chosenRight) ? chosenRight : rightPanels[0];
  const [sheet, setSheet] = useState<PanelKey | null>(null);
  const [seatsOpen, setSeatsOpen] = useState(false);
  const [traces, setTraces] = useState(false);
  const [drafts, setDrafts] = useState<GameDraft[]>([]);
  const [draftShown, setDraftShown] = useState<Record<string, number>>({});
  const [openedSeq, setOpenedSeq] = useState(() => game.last_read_seq);
  const [messageTab, setMessageTab] = useState<MessageSubTab>("whispers");
  const [unreadWhisper, setUnreadWhisper] = useState(false);
  const [tabPulse, setTabPulse] = useState<Partial<Record<PanelKey, number>>>({});
  const [highlightedEventId, setHighlightedEventId] = useState<string | null>(null);
  const highlightTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const readRequest = useRef({ view: "", seq: 0 });

  const view = gameViewKey(game);
  const [draftView, setDraftView] = useState(view);

  if (draftView !== view) {
    setDraftView(view);
    setDrafts([]);
    setDraftShown({});
    setOpenedSeq(game.last_read_seq);
  }

  // Keep the entry cursor fixed while local commits advance the durable cursor.
  const baselineSeq = openedSeq;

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
    setDraftShown((previous) => (previous[seatId] === shown ? previous : { ...previous, [seatId]: shown }));
  }, []);

  const handleConsumeDraftProgress = useCallback((seatId: string) => {
    setDraftShown((previous) => {
      if (!(seatId in previous)) return previous;

      return Object.fromEntries(Object.entries(previous).filter(([id]) => id !== seatId));
    });
  }, []);

  const playback = useStoryPlayback({
    liveEvents: livePlaybackEvents,
    viewKey: `${game.id}:${view}`,
    draftShownBySeat: draftShown,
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

  const [unread, setUnread] = useState<Partial<Record<PanelKey, boolean>>>({});
  const myClues = useSeatReveals(game, game.my_seat_id, !game.gm);
  const [seen, setSeen] = useState<ReadonlySet<string> | null>(null);

  const current = useMemo<ReadonlySet<string>>(() => new Set(myClues.reveals.map((event) => event.id)), [myClues.reveals]);

  if (seen === null && myClues.ready) setSeen(current);

  const visibleLeft: LeftPanelKey | null = isPhone || narrow
    ? (isLeftPanelKey(sheet) ? sheet : null)
    : (leftCollapsed ? null : leftPanel);

  const visibleRight: RightPanelKey | null = isPhone || compact
    ? (isRightPanelKey(sheet) ? sheet : null)
    : (rightCollapsed ? null : rightPanel);

  const openLeft = (key: LeftPanelKey) => {
    setChosenLeft(key);
    setUnread((previous) => ({ ...previous, [key]: false }));

    if (key === "archive") setUnreadWhisper(false);
  };

  const openRight = (key: RightPanelKey) => {
    setChosenRight(key);
    setUnread((previous) => ({ ...previous, [key]: false }));

    if (key === "messages" && unreadWhisper) {
      setMessageTab("whispers");
      setUnreadWhisper(false);
    }

    if (key !== "note") setSeen(current);
  };

  const openSheet = (key: PanelKey) => {
    setSheet(key);

    if (isLeftPanelKey(key)) openLeft(key);
    else openRight(key);
  };

  const closeSheet = () => {
    if (sheet === "note") setSeen(current);
    setSheet(null);
  };

  const handleChangeMessageTab = (next: MessageSubTab) => {
    setMessageTab(next);

    if (next === "whispers") setUnreadWhisper(false);
  };

  const markLeft = (key: LeftPanelKey) => {
    if (visibleLeft !== key) {
      setUnread((previous) => ({ ...previous, [key]: true }));
      setTabPulse((previous) => ({ ...previous, [key]: (previous[key] ?? 0) + 1 }));
    }
  };

  const markRight = (key: RightPanelKey) => {
    if (visibleRight !== key) {
      setUnread((previous) => ({ ...previous, [key]: true }));
      setTabPulse((previous) => ({ ...previous, [key]: (previous[key] ?? 0) + 1 }));
    }
  };

  const connection = useGameStream(game.id, gameViewKey(game), {
    onDraft: (draft) => {
      setDrafts((previous) => [...previous.filter((item) => item.seat_id !== draft.seat_id || item.field !== draft.field), draft]);
    },
    onEvent: (event) => {
      setDrafts((previous) => previous.filter((item) => item.seat_id !== event.author_seat_id));

      // A clue for this seat lands in the notebook as well as the story or the private thread.
      if (game.my_seat_id && revealsFor([event], game.my_seat_id).length > 0) markRight("note");

      if (isPrivateEvent(event) && event.author_seat_id !== game.my_seat_id) {
        if (rightPanels.includes("messages")) {
          if (!(visibleRight === "messages" && messageTab === "whispers")) setUnreadWhisper(true);
          markRight("messages");
        } else if (leftPanels.includes("archive")) {
          if (visibleLeft !== "archive") setUnreadWhisper(true);
          markLeft("archive");
        }
      }
    },
    onWorking: (working: GameWorking) => {
      qc.setQueryData<GameDetail>(qk.game(game.id), (previous) => previous && {
        ...previous,
        busy: working.busy,
        working_seat_id: working.seat_id ?? null,
        working_phase: working.phase ?? null,
        error: working.error ?? null,
      });

      if (!working.busy) setDrafts([]);
    },
  });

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

    if (isPhone || compact) setSheet(null);
  }, [compact, isPhone, playback, reducedMotion, setStoryView]);

  const thinking = game.busy ? game.working_seat_id : null;
  const live = game.status === "active";
  const earlier = useEarlierEvents(game.id, gameViewKey(game), events.data?.at(0)?.seq ?? 1);
  const canPost = live && game.my_seat_id !== null && game.me?.role !== "gm";

  const dock = useMemo(() => resolveTableDock({
    game: {
      status: game.status,
      pace: game.pace,
      busy: game.busy,
      working_seat_id: game.working_seat_id,
      working_phase: game.working_phase,
      error: game.error,
      my_seat_id: game.my_seat_id,
      me_role: game.me?.role ?? null,
      pending_speakers: game.pending_speakers,
      pending_roll_seat_id: game.pending_roll?.seat_id ?? null,
      seats: game.seats,
    },
    hasLocalWork: playback.hasLocalWork,
    composerFocused,
    hasComposerDraft,
  }), [composerFocused, game, hasComposerDraft, playback.hasLocalWork]);

  const handleServerContinue = useCallback(() => {
    if (!game.busy && game.pace !== "paused") resume.mutate(undefined);
  }, [game.busy, game.pace, resume]);

  const handlePlayerPass = useCallback(() => {
    if (!game.busy && game.pace !== "paused") pass.mutate(undefined);
  }, [game.busy, game.pace, pass]);

  const errorMessage = game.error
    ? `没能接着往下写：${game.error}`
    : pass.error
      ? errorText(pass.error)
      : resume.error
      ? errorText(resume.error)
      : undefined;

  const canRetry = live && !game.busy && game.pace !== "paused" && (dock.canRetryError || Boolean(resume.error));

  const dockErrorStrip = errorMessage ? (
    <TableDockStatus
      tone="danger"
      compact
      message={errorMessage}
      action={canRetry ? (
        <Button size="sm" loading={resume.isPending} onClick={handleServerContinue}>
          继续重试
        </Button>
      ) : undefined}
    />
  ) : undefined;

  const dockPlaybackCard = dock.fullPlaybackCard && playback.progress ? (
    <TablePlaybackCard
      title={playback.progress.title}
      stepText={playback.progress.stepText}
      nextText={playback.progress.nextText}
      actionLabel={playback.progress.actionLabel}
      progress={playback.progress.progress}
      ready={playback.waitingForContinue}
      showShortcut={!isPhone}
      onAdvance={playback.advance}
    />
  ) : dock.spectatorCanAdvance ? (
    <TablePlaybackCard
      actionLabel="继续"
      ariaLabel="继续下一轮"
      showShortcut={false}
      ready
      loading={resume.isPending}
      onAdvance={handleServerContinue}
    />
  ) : undefined;

  const dockNotice = dock.compactPlaybackNotice && playback.progress ? (
    <TablePlaybackNotice
      title={playback.progress.title}
      stepText={playback.progress.stepText}
      nextText={playback.progress.nextText}
      actionLabel={playback.progress.actionLabel}
      progress={playback.progress.progress}
      onAdvance={playback.advance}
    />
  ) : dock.playerCanAdvance ? (
    <TableDockStatus
      compact
      message={dock.statusMessage ?? "故事在等下一步"}
      action={(
        <Button size="sm" loading={resume.isPending} onClick={handleServerContinue}>
          继续
        </Button>
      )}
    />
  ) : dock.statusMessage && (canPost || (live && game.me?.role === "gm")) ? (
    <TableDockStatus compact message={dock.statusMessage} />
  ) : undefined;

  const dockStatusCard = !dockPlaybackCard && dock.statusMessage ? (
    <TableDockStatus message={dock.statusMessage} />
  ) : undefined;

  const composer = canPost
    ? (
      <PlayerComposer
        game={game}
        canSpeak={dock.canPlayerSpeak}
        deferPrimary={playback.hasLocalWork}
        onSkip={dock.canPlayerSkip ? handlePlayerPass : undefined}
        skipLoading={pass.isPending}
        onFocusChange={setComposerFocused}
        onDraftChange={setHasComposerDraft}
      />
    )
    : live && game.me?.role === "gm"
      ? (
        <GmComposer
          game={game}
          deferPrimary={playback.hasLocalWork}
          onFocusChange={setComposerFocused}
          onDraftChange={setHasComposerDraft}
        />
      )
      : null;

  const roll = live ? game.pending_roll : null;
  const rollMine = roll?.seat_id === game.my_seat_id;
  const myTurn = Boolean(live && game.my_seat_id && game.pending_speakers[0] === game.my_seat_id);

  const rollPrompt = roll ? (
    <RollPrompt
      game={game}
      seatId={roll.seat_id}
      request={roll}
      who={roll.seat_id === game.my_seat_id ? "你" : seatNameOf(game.seats, roll.seat_id)}
      waiting={roll.seat_id !== game.my_seat_id && game.me?.role !== "gm"}
      deferPrimary={playback.hasLocalWork}
      onBeginGrab={rollStage.beginGrab}
      onAbortGrab={rollStage.cancelGrab}
    />
  ) : null;

  const ctx: TableCtx = {
    game,
    storyView,
    onChangeStoryView: setStoryView,
    roleMode,
    isGuest,
    compact,
    narrow,
    leftCollapsed,
    rightCollapsed,
    leftWidth,
    rightWidth,
    onToggleLeft: () => {
      const next = !leftCollapsed;
      setLeftCollapsed(next);
      setLeftCollapsedPref(next);

      if (!next) {
        setUnread((previous) => ({ ...previous, [leftPanel]: false }));

        if (leftPanel === "archive") setUnreadWhisper(false);
      }

      writeTableLayoutPrefs(game.id, {
        leftWidth,
        rightWidth,
        leftCollapsed: next,
        rightCollapsed: rightCollapsedPref,
      });
    },
    onToggleRight: () => {
      const next = !rightCollapsed;
      setRightCollapsed(next);
      setRightCollapsedPref(next);

      if (!next) {
        setUnread((previous) => ({ ...previous, [rightPanel]: false }));

        if (rightPanel === "messages" && unreadWhisper) {
          setMessageTab("whispers");
          setUnreadWhisper(false);
        }
      } else if (rightPanel === "note") {
        setSeen(current);
      }

      writeTableLayoutPrefs(game.id, {
        leftWidth,
        rightWidth,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: next,
      });
    },
    onChangeLeftWidth: setLeftWidth,
    onCommitLeftWidth: (next) => {
      setLeftWidth(next);
      writeTableLayoutPrefs(game.id, {
        leftWidth: next,
        rightWidth,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: rightCollapsedPref,
      });
    },
    onResetLeftWidth: () => {
      const next = TABLE_WING_LIMITS.left.default;
      setLeftWidth(next);
      writeTableLayoutPrefs(game.id, {
        leftWidth: next,
        rightWidth,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: rightCollapsedPref,
      });
    },
    onChangeRightWidth: setRightWidth,
    onCommitRightWidth: (next) => {
      setRightWidth(next);
      writeTableLayoutPrefs(game.id, {
        leftWidth,
        rightWidth: next,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: rightCollapsedPref,
      });
    },
    onResetRightWidth: () => {
      const next = TABLE_WING_LIMITS.right.default;
      setRightWidth(next);
      writeTableLayoutPrefs(game.id, {
        leftWidth,
        rightWidth: next,
        leftCollapsed: leftCollapsedPref,
        rightCollapsed: rightCollapsedPref,
      });
    },
    leftPanels,
    leftPanel,
    openLeft,
    rightPanels,
    rightPanel,
    openRight,
    sheet,
    openSheet,
    closeSheet,
    unread,
    tabPulse,
    unreadWhisper,
    messageTab,
    onChangeMessageTab: handleChangeMessageTab,
    me: game.me ?? null,
    seen: seen ?? current,
    connection,
    onTraces: () => { setTraces(true); },
    onOpenSeats: () => { setSeatsOpen(true); },
    events,
    historicalEvents,
    playback,
    onDraftProgress: handleDraftProgress,
    drafts,
    thinking,
    earlier: { available: earlier.available, load: earlier.load },
    isRollStaging: rollStage.isStaging,
    landedRollId: rollStage.landedId,
    rollPrompt,
    rollMine,
    myTurn,
    showEnded: dock.showEnded,
    dockErrorStrip,
    dockNotice,
    dockPlaybackCard,
    dockStatusCard,
    composer,
    highlightedEventId,
    onJumpToEvent: jumpToEvent,
    theme: tableTheme.theme,
    themePresets: tableTheme.presets,
    onSelectThemePreset: tableTheme.setPreset,
    onSelectCustomColor: tableTheme.setCustomColor,
  };

  return (
    <ThemeScope theme={tableTheme.theme} className="table-layout">
      {isPhone ? <PhoneLayout ctx={ctx} /> : <TableLayout ctx={ctx} />}
      {seatsOpen && !isGuest ? (
        <Dialog open title="座位与邀请" onClose={() => { setSeatsOpen(false); }} wide>
          <SeatsPanel game={game} />
        </Dialog>
      ) : null}
      {traces ? (
        <Dialog open title="调用记录" onClose={() => { setTraces(false); }} wide>
          <TraceList gameId={game.id} seatName={(id) => seatNameOf(game.seats, id)} />
        </Dialog>
      ) : null}
      {rollStage.open ? (
        <RollStageOverlay
          entry={rollStage.active}
          grab={rollStage.manual?.preview}
          onCommitGrab={rollStage.commitGrab}
          onCancelGrab={rollStage.cancelGrab}
          onComplete={rollStage.completeActive}
        />
      ) : null}
    </ThemeScope>
  );
}

export function TablePage() {
  const { gameId = "" } = useParams();
  const guest = useGuestSession();
  const game = useGame(gameId);
  const gameTitle = game.data?.title;

  useEffect(() => {
    document.title = gameTitle ? `${gameTitle} · Fireside` : "Fireside";

    return () => { document.title = "Fireside"; };
  }, [gameTitle]);

  if (guest && guest.gameId !== gameId) return <Navigate replace to={`/play/${guest.gameId}`} />;

  if (guest && isApiError(game.error) && (game.error.code === "E_VISIBILITY_DENIED" || game.error.code === "E_AUTH_REQUIRED")) {
    return (
      <main className="join-page">
        <div className="join-card">
          <span className="brand-mark" aria-hidden="true"><Icon name="flame" size={28} /></span>
          <h1>这个座位换人了</h1>
          <p>想回到桌上的话，请向 GM 要一个新的邀请链接。</p>
        </div>
      </main>
    );
  }

  return (
    <main className="table-page">
      <QueryState q={game}>
        {(detail: GameDetail): ReactNode => <Table key={detail.id + (detail.my_seat_id ?? "observer")} game={detail} isGuest={Boolean(guest)} />}
      </QueryState>
    </main>
  );
}
