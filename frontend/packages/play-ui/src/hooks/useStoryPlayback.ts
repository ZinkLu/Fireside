import { useSnapshotState } from "@fireside/ui";
/** Serial Visual Novel playback hook for Story Table feeds (shared by web and design). */
import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, type MouseEvent } from "react";
import { stripOuterScriptWrapper } from "../components/scriptText";
import { countBlockChars, countInlineChars, parseStoryBlocks, parseStoryInline } from "@fireside/domain/story-markdown";
import {
  advancePlayback,
  buildPlaybackBeats,
  countPendingSteps,
  describePlaybackProgress,
  flushPlaybackThrough,
  INITIAL_PLAYBACK_STATE,
  isCleanFeedAdvanceClick,
  reconcilePlayback,
  type PlaybackProgressSummary,
  type PlaybackSourceEvent,
  type PlaybackState,
  type StoryBeat,
} from "../components/storyPlayback";

const INTERACTIVE_CLICK_SELECTOR = "a, button, input, textarea, select, summary, details, label, [role='button'], [role='link'], [contenteditable='true']";

function measureStoryVisibleLength(kind: string, text: string): number {
  if (kind === "narration") return countBlockChars(parseStoryBlocks(text, false));

  if (kind === "speech" || kind === "action") return countInlineChars(parseStoryInline(text, false));

  return text.length;
}

function isInteractiveKeyboardTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;

  if (target.isContentEditable) return true;

  const tag = target.tagName;

  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON" || tag === "A") return true;

  return Boolean(target.closest("[contenteditable='true'], [role='textbox'], [role='dialog'], [role='menu']"));
}

function isInteractiveClickTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false;

  return Boolean(target.closest(INTERACTIVE_CLICK_SELECTOR));
}

const EMPTY_PROGRESS: Readonly<Record<string, number>> = {};

export interface UseStoryPlaybackOptions<E extends PlaybackSourceEvent> {
  /** Only live events arriving after the table opened (historical events bypass this hook). */
  liveEvents: readonly E[];
  /** Reset playback state whenever the active game/view changes. */
  viewKey: string;
  /** Latest visible character progress from live DraftLine, keyed by seat_id. */
  draftShownBySeat?: Readonly<Record<string, number>>;
  /** Called once draft progress for a seat is consumed into a committed beat. */
  onConsumeDraftProgress?: (seatId: string) => void;
  /** Enable Spacebar shortcut to advance queued beats when no input/button is focused. */
  keyboardShortcut?: boolean;
}

export interface StoryPlaybackController<E extends PlaybackSourceEvent> {
  readonly beats: readonly StoryBeat<E>[];
  readonly visibleBeats: readonly StoryBeat<E>[];
  readonly activeIndex: number;
  readonly activeSettled: boolean;
  readonly activeFrom: number;
  readonly activeInstant: boolean;
  readonly pendingBeatCount: number;
  readonly pendingStepCount: number;
  /** True while the active beat is streaming or more beats wait in the local queue. */
  readonly hasLocalWork: boolean;
  /** True when the active beat has finished streaming and waits for user confirmation to show the next beat. */
  readonly waitingForContinue: boolean;
  /** Structured progress copy and hairline ratio while local playback work is active. */
  readonly progress: PlaybackProgressSummary | null;
  /** Fast-forward current beat or release the next queued beat. Returns false if local queue is empty. */
  readonly advance: () => boolean;
  /** Click handler for the story feed container that advances local beats while ignoring text selection and interactive children. */
  readonly onFeedClick: (event: MouseEvent<HTMLElement>) => void;
  /** Mark the currently streaming beat as finished. */
  readonly markActiveSettled: () => void;
  /** Reveal queued beats up through a specific event id (e.g. chapter or roll jump). */
  readonly flushThrough: (eventId: string) => void;
  /** Reveal every queued beat when the reader explicitly jumps to latest. */
  readonly flushLatest: () => void;
}

/** Drive manual serial beat-by-beat streaming playback with Spacebar and click-to-advance support. */
export function useStoryPlayback<E extends PlaybackSourceEvent>({
  liveEvents,
  viewKey,
  draftShownBySeat = EMPTY_PROGRESS,
  onConsumeDraftProgress,
  keyboardShortcut = true,
}: UseStoryPlaybackOptions<E>): StoryPlaybackController<E> {
  const beats = useMemo(
    () => buildPlaybackBeats(liveEvents, measureStoryVisibleLength, stripOuterScriptWrapper),
    [liveEvents],
  );

  const [session, updateSession] = useSnapshotState(() => ({ viewKey, state: INITIAL_PLAYBACK_STATE }));

  const project = useCallback((previous: typeof session) => reconcilePlayback(
    previous.viewKey === viewKey ? previous.state : INITIAL_PLAYBACK_STATE, beats, draftShownBySeat,
  ), [viewKey, beats, draftShownBySeat]);

  const reconciled = project(session);

  const setState = useCallback((update: (state: PlaybackState) => PlaybackState) => {
    updateSession(previous => {
      const state = update(project(previous));

      return previous.viewKey === viewKey && previous.state === state ? previous : { viewKey, state };
    });
  }, [project, viewKey, updateSession]);

  useLayoutEffect(() => {
    if (session.viewKey !== viewKey || reconciled !== session.state) setState(state => state);
  }, [session, viewKey, reconciled, setState]);

  const consume = useEffectEvent((seatId: string) => {
    if ((draftShownBySeat[seatId] ?? 0) > 0) onConsumeDraftProgress?.(seatId);
  });

  // Clear consumed draft progress once a seat's committed beat releases from a live draft.
  useEffect(() => {
    if (reconciled.releasedCount <= 0) return;
    const head = beats.at(reconciled.releasedCount - 1);
    const seatId = head?.event.authorSeatId ?? "";

    if (seatId) consume(seatId);
  }, [beats, reconciled.releasedCount]);

  const visibleBeats = useMemo(
    () => beats.slice(0, reconciled.releasedCount),
    [beats, reconciled.releasedCount],
  );

  const pendingBeatCount = Math.max(0, beats.length - reconciled.releasedCount);

  const pendingStepCount = useMemo(
    () => countPendingSteps(beats, reconciled.releasedCount),
    [beats, reconciled.releasedCount],
  );

  const hasLocalWork = !reconciled.activeSettled || pendingBeatCount > 0;
  const waitingForContinue = reconciled.activeSettled && pendingBeatCount > 0;

  const progress = useMemo(
    () => describePlaybackProgress({ beats, state: reconciled, pendingStepCount }),
    [beats, pendingStepCount, reconciled],
  );

  const markActiveSettled = useCallback(() => {
    setState((previous) => (previous.activeSettled ? previous : { ...previous, activeSettled: true }));
  }, [setState]);

  const advance = useCallback(() => {
    if (!hasLocalWork) return false;
    setState((previous) => advancePlayback(previous, beats).nextState);

    return true;
  }, [beats, hasLocalWork, setState]);

  const onFeedClick = useCallback((event: MouseEvent<HTMLElement>) => {
    if (!hasLocalWork) return;

    const selectionText = typeof window !== "undefined" ? window.getSelection()?.toString().trim() ?? "" : "";

    const clean = isCleanFeedAdvanceClick({
      defaultPrevented: event.defaultPrevented,
      button: event.button,
      metaKey: event.metaKey,
      ctrlKey: event.ctrlKey,
      altKey: event.altKey,
      shiftKey: event.shiftKey,
      hasSelection: selectionText.length > 0,
      interactiveTarget: isInteractiveClickTarget(event.target),
    });

    if (!clean) return;
    setState((previous) => advancePlayback(previous, beats).nextState);
  }, [beats, hasLocalWork, setState]);

  const flushThrough = useCallback((eventId: string) => {
    setState((previous) => flushPlaybackThrough(previous, beats, eventId));
  }, [beats, setState]);

  const flushLatest = useCallback(() => {
    const latest = beats.at(-1)?.eventId;

    if (latest) setState((previous) => flushPlaybackThrough(previous, beats, latest));
  }, [beats, setState]);

  // Space advances active/queued beats when the reader is not focused inside an editable control or button.
  useEffect(() => {
    if (!keyboardShortcut || !hasLocalWork) return;

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== " " || event.repeat || event.metaKey || event.ctrlKey || event.altKey) return;

      if (isInteractiveKeyboardTarget(event.target)) return;
      event.preventDefault();
      setState((previous) => advancePlayback(previous, beats).nextState);
    };

    window.addEventListener("keydown", onKeyDown);

    return () => { window.removeEventListener("keydown", onKeyDown); };
  }, [beats, hasLocalWork, keyboardShortcut, setState]);

  return {
    beats,
    visibleBeats,
    activeIndex: reconciled.releasedCount - 1,
    activeSettled: reconciled.activeSettled,
    activeFrom: reconciled.activeFrom,
    activeInstant: reconciled.activeInstant,
    pendingBeatCount,
    pendingStepCount,
    hasLocalWork,
    waitingForContinue,
    progress,
    advance,
    onFeedClick,
    markActiveSettled,
    flushThrough,
    flushLatest,
  };
}
