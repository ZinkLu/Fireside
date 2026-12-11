/** Pure beat-splitting, click-guard, and serial Visual Novel playback state machine for Story Table feeds. */

export interface PlaybackSourceEvent {
  readonly id: string;
  readonly kind: string;
  readonly text: string;
  readonly authorSeatId?: string | null;
  readonly speaker?: string;
  readonly isOwn?: boolean;
  /** Legacy playback beats stored while prose was split with `///`; new events have none. */
  readonly beats?: readonly string[];
}

export interface StoryBeat<E extends PlaybackSourceEvent = PlaybackSourceEvent> {
  readonly beatId: string;
  readonly eventId: string;
  readonly event: E;
  readonly partIndex: number;
  readonly partCount: number;
  readonly text: string;
  readonly visibleLength: number;
  readonly gating: boolean;
  readonly streamable: boolean;
  readonly isOwn: boolean;
}

export interface PlaybackState {
  /** Number of live beats released into the visible feed (0..beats.length). */
  readonly releasedCount: number;
  /** Beat index where the current unread batch started (for batch step progress). */
  readonly batchStartIndex: number;
  /** True once the latest released beat has finished streaming (or is non-streamable). */
  readonly activeSettled: boolean;
  /** Initial visible character count for the active beat when handed off from a live draft. */
  readonly activeFrom: number;
  /** True when the reader fast-forwarded the active beat to completion. */
  readonly activeInstant: boolean;
  /** Total live beat count observed during the last reconciliation. */
  readonly seenCount: number;
}

export const INITIAL_PLAYBACK_STATE: PlaybackState = {
  releasedCount: 0,
  batchStartIndex: 0,
  activeSettled: true,
  activeFrom: 0,
  activeInstant: false,
  seenCount: 0,
};

const PROSE_KINDS = new Set(["narration", "speech", "action"]);

type ReadingBlockKind = "prose" | "quote" | "list" | "indented" | "heading" | "rule";

/** One or more blank lines; a line holding only spaces or tabs is blank. */
const BLANK_LINES = /\n(?:[ \t]*\n)+/;
const QUOTE_BLOCK = /^[ \t]*>/;
const LIST_BLOCK = /^[ \t]*(?:[-*+]|[0-9]+[.)]) /;
const RULE_BLOCK = /^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*$/;
const HEADING_BLOCK = /^#{1,6}[ \t]/;

/** The kind of Markdown block a blank-line chunk opens, read from its first line. */
function readingBlockKind(chunk: string): ReadingBlockKind {
  const line = chunk.split("\n", 1)[0] ?? "";

  if (QUOTE_BLOCK.test(line)) return "quote";

  if (LIST_BLOCK.test(line)) return "list";

  if (RULE_BLOCK.test(line)) return "rule";

  if (HEADING_BLOCK.test(line)) return "heading";

  return line.startsWith("  ") || line.startsWith("\t") ? "indented" : "prose";
}

/** Whether a block continues the beat whose blocks so far have these kinds. */
function joinsReadingBeat(kinds: readonly ReadingBlockKind[], kind: ReadingBlockKind): boolean {
  const body = kinds.find((item) => item !== "heading" && item !== "rule");

  // A heading or a rule leads into the next block, and a rule closes the block before it.
  if (body === undefined || kind === "rule") return true;

  if (body === "quote") return kind === "quote";

  if (body === "list") return kind === "list" || kind === "indented";

  return false;
}

/**
 * Split prose into reading beats: the blank-line-separated Markdown blocks a reader takes one at a time.
 *
 * Mirrors `fireside_play.reading` on the server, which caps live drafts at the first beat: a blockquote or a list stays
 * one beat across the blank lines inside it, a heading leads into the block after it, a horizontal rule stays with the
 * block before it, and every other paragraph is a beat of its own. Single line breaks stay inside a beat.
 */
export function readingBeats(text: string): string[] {
  const normalized = text.replaceAll("\r\n", "\n").trim();

  if (!normalized) return [];

  const beats: string[] = [];
  let group: string[] = [];
  let kinds: ReadingBlockKind[] = [];

  for (const chunk of normalized.split(BLANK_LINES)) {
    if (!chunk.trim()) continue;

    const kind = readingBlockKind(chunk);

    if (group.length > 0 && !joinsReadingBeat(kinds, kind)) {
      beats.push(group.join("\n\n"));
      group = [];
      kinds = [];
    }

    // A beat starts flush; a block joining it keeps its indentation, which nests it in the list it continues.
    group.push(group.length > 0 ? chunk.trimEnd() : chunk.trim());
    kinds.push(kind);
  }

  if (group.length > 0) beats.push(group.join("\n\n"));

  return beats;
}

/** The first reading beat of prose; a live draft never shows more. */
export function firstReadingBeat(text: string): string {
  return readingBeats(text)[0] ?? "";
}

export type VisibleLengthMeasure = (kind: string, text: string) => number;

export type OuterWrapperStripper = (text: string, kind: "speech" | "action") => string;

const defaultMeasure: VisibleLengthMeasure = (_kind, text) => text.length;
const identityStripWrapper: OuterWrapperStripper = (text) => text;

/** Remove one outer quote pair spanning several beats so the first and last beats keep no half-quotes. */
function stripWrapperAcrossBeats(
  parts: readonly string[],
  kind: "speech" | "action",
  stripWrapper: OuterWrapperStripper,
): string[] {
  const joint = "\u0000";
  const outer = `${parts[0] ?? ""}${joint}${parts.at(-1) ?? ""}`;
  const stripped = stripWrapper(outer, kind);

  if (stripped === outer.trim()) return [...parts];

  const [head = "", tail = ""] = stripped.split(joint);

  return trimmedNonEmpty([head, ...parts.slice(1, -1), tail]);
}

function trimmedNonEmpty(parts: readonly string[]): string[] {
  return parts.flatMap((part) => {
    const trimmed = part.trim();

    return trimmed ? [trimmed] : [];
  });
}

/** The prose segments of one event: its reading beats, or the beats a legacy event stored when it has several. */
function proseSegments(event: PlaybackSourceEvent, stripWrapper: OuterWrapperStripper): string[] {
  const legacy = trimmedNonEmpty(event.beats ?? []);

  if (legacy.length > 1) {
    // Events stored while `///` split prose replay those beats; a blank line inside one stays inside it.
    return event.kind === "speech" || event.kind === "action"
      ? stripWrapperAcrossBeats(legacy, event.kind, stripWrapper)
      : legacy;
  }

  const rawParts = readingBeats(event.text);

  // Avoid split half-quotes turning into doubled 「「...」 / 「...」」 wrappers across paragraph beats.
  return rawParts.length > 1 && (event.kind === "speech" || event.kind === "action")
    ? readingBeats(stripWrapper(event.text, event.kind))
    : rawParts;
}

/** Expand live events into ordered playback beats: reading beats, or the beats a legacy event stored. */
export function buildPlaybackBeats<E extends PlaybackSourceEvent>(
  events: readonly E[],
  measureVisible: VisibleLengthMeasure = defaultMeasure,
  stripWrapper: OuterWrapperStripper = identityStripWrapper,
): StoryBeat<E>[] {
  const beats: StoryBeat<E>[] = [];

  for (const event of events) {
    const isProse = PROSE_KINDS.has(event.kind);
    const isOwn = Boolean(event.isOwn);

    if (isProse) {
      const parts = proseSegments(event, stripWrapper);
      const segments = parts.length > 0 ? parts : [event.text];

      for (const [index, segment] of segments.entries()) {
        beats.push({
          beatId: segments.length > 1 ? `${event.id}#${String(index)}` : event.id,
          eventId: event.id,
          event,
          partIndex: index,
          partCount: segments.length,
          text: segment,
          visibleLength: measureVisible(event.kind, segment),
          gating: !isOwn,
          streamable: !isOwn,
          isOwn,
        });
      }
    } else {
      beats.push({
        beatId: event.id,
        eventId: event.id,
        event,
        partIndex: 0,
        partCount: 1,
        text: event.text,
        visibleLength: 0,
        gating: false,
        streamable: false,
        isOwn,
      });
    }
  }

  return beats;
}

/** Advance the release cursor through leading non-gating cues plus at most one gating prose beat. */
export function nextCursorAfterRelease<E extends PlaybackSourceEvent>(
  beats: readonly StoryBeat<E>[],
  currentCursor: number,
): number {
  let next = Math.min(Math.max(0, currentCursor), beats.length);

  while (next < beats.length) {
    const beat = beats[next];
    next += 1;

    if (beat.gating) break;
  }

  return next;
}

interface DraftHandoffResult {
  readonly nextCursor: number;
  readonly activeFrom: number;
  readonly activeSettled: boolean;
}

export interface AdvancePlaybackResult {
  readonly nextState: PlaybackState;
  readonly consumed: boolean;
}

/**
 * Release the next step, resuming its first beat where the seat's live draft had reached.
 *
 * A live draft only ever shows the first beat of what a seat is writing, so the hand-off continues that beat from the
 * draft's visible characters without retyping them, and every later beat still waits for the reader.
 */
function releaseWithDraftHandoff<E extends PlaybackSourceEvent>(
  beats: readonly StoryBeat<E>[],
  startCursor: number,
  draftShownBySeat: Readonly<Record<string, number>>,
): DraftHandoffResult {
  const nextCursor = nextCursorAfterRelease(beats, startCursor);
  const head = nextCursor > 0 ? beats.at(nextCursor - 1) : undefined;

  if (!head?.streamable) return { nextCursor, activeFrom: 0, activeSettled: true };

  const seatId = head.event.authorSeatId ?? "";
  const shown = seatId && head.partIndex === 0 ? Math.max(0, draftShownBySeat[seatId] ?? 0) : 0;
  const activeFrom = Math.min(shown, head.visibleLength);

  return { nextCursor, activeFrom, activeSettled: activeFrom >= head.visibleLength };
}

/** Reconcile playback cursor state when the live beat list changes (arrivals, own posts, or resets). */
export function reconcilePlayback<E extends PlaybackSourceEvent>(
  state: PlaybackState,
  beats: readonly StoryBeat<E>[],
  draftShownBySeat: Readonly<Record<string, number>> = {},
): PlaybackState {
  if (beats.length < state.releasedCount) {
    return {
      releasedCount: beats.length,
      batchStartIndex: beats.length,
      activeSettled: true,
      activeFrom: 0,
      activeInstant: false,
      seenCount: beats.length,
    };
  }

  if (beats.length === state.seenCount) return state;

  let nextState = state;
  let lastOwnIndex = -1;

  for (let index = state.releasedCount; index < beats.length; index += 1) {
    if (beats[index].isOwn) lastOwnIndex = index;
  }

  // Own submissions flush any pending earlier beats so chronological order stays intact.
  if (lastOwnIndex >= 0) {
    nextState = {
      releasedCount: lastOwnIndex + 1,
      batchStartIndex: lastOwnIndex + 1,
      activeSettled: true,
      activeFrom: 0,
      activeInstant: true,
      seenCount: lastOwnIndex + 1,
    };
  }

  const wasIdle = nextState.releasedCount === nextState.seenCount && nextState.activeSettled;

  if (wasIdle && nextState.releasedCount < beats.length) {
    const batchStartIndex = nextState.releasedCount;
    const release = releaseWithDraftHandoff(beats, nextState.releasedCount, draftShownBySeat);

    return {
      releasedCount: release.nextCursor,
      batchStartIndex,
      activeSettled: release.activeSettled,
      activeFrom: release.activeFrom,
      activeInstant: false,
      seenCount: beats.length,
    };
  }

  return {
    ...nextState,
    seenCount: beats.length,
  };
}

/** Handle a manual advance step: finish current streaming beat first, then release next beat. */
export function advancePlayback<E extends PlaybackSourceEvent>(
  state: PlaybackState,
  beats: readonly StoryBeat<E>[],
): AdvancePlaybackResult {
  if (!state.activeSettled) {
    return {
      nextState: {
        ...state,
        activeSettled: true,
        activeInstant: true,
      },
      consumed: true,
    };
  }

  if (state.releasedCount < beats.length) {
    const nextCursor = nextCursorAfterRelease(beats, state.releasedCount);
    const head = nextCursor > 0 ? beats.at(nextCursor - 1) : undefined;
    const shouldStream = head !== undefined && head.streamable && head.visibleLength > 0;

    return {
      nextState: {
        ...state,
        releasedCount: nextCursor,
        activeSettled: !shouldStream,
        activeFrom: 0,
        activeInstant: false,
      },
      consumed: true,
    };
  }

  return { nextState: state, consumed: false };
}

/** Flush queued beats through the requested event id so chapter/roll jumps always find their target anchor. */
export function flushPlaybackThrough<E extends PlaybackSourceEvent>(
  state: PlaybackState,
  beats: readonly StoryBeat<E>[],
  eventId: string,
): PlaybackState {
  let targetIndex = -1;

  for (let index = beats.length - 1; index >= 0; index -= 1) {
    if (beats[index].eventId === eventId) {
      targetIndex = index;
      break;
    }
  }

  if (targetIndex < 0 || targetIndex < state.releasedCount) return state;

  return {
    ...state,
    releasedCount: targetIndex + 1,
    batchStartIndex: targetIndex + 1,
    activeSettled: true,
    activeFrom: 0,
    activeInstant: true,
  };
}

/** Count how many remaining gating beats (or trailing non-gating groups) wait behind the current cursor. */
export function countPendingSteps<E extends PlaybackSourceEvent>(
  beats: readonly StoryBeat<E>[],
  releasedCount: number,
): number {
  let cursor = Math.min(Math.max(0, releasedCount), beats.length);
  let steps = 0;

  while (cursor < beats.length) {
    const next = nextCursorAfterRelease(beats, cursor);

    if (next <= cursor) break;
    steps += 1;
    cursor = next;
  }

  return steps;
}

/** Identify the human-readable speaker/kind label for the next queued playback step. */
export function nextBeatSpeakerLabel<E extends PlaybackSourceEvent>(
  beats: readonly StoryBeat<E>[],
  releasedCount: number,
): string | undefined {
  if (releasedCount >= beats.length) return undefined;

  const nextCursor = nextCursorAfterRelease(beats, releasedCount);
  const head = nextCursor > releasedCount ? beats.at(nextCursor - 1) : undefined;

  if (!head) return undefined;

  if (head.event.kind === "narration") return "旁白";

  if (head.event.kind === "speech" || head.event.kind === "action") {
    const speaker = head.event.speaker?.trim() ?? "";

    return speaker.length > 0 ? speaker : "角色";
  }

  if (head.event.kind === "scene") return "新场景";

  if (head.event.kind === "roll") return "检定";

  if (head.event.kind === "state") return "状态变化";

  if (head.event.kind === "reveal") return "线索";

  return undefined;
}

export interface PlaybackProgressInput<E extends PlaybackSourceEvent = PlaybackSourceEvent> {
  readonly beats: readonly StoryBeat<E>[];
  readonly state: PlaybackState;
  readonly pendingStepCount: number;
}

export interface PlaybackProgressSummary {
  /** Concise next speaker/beat label (empty when fast-forwarding the final streaming beat). */
  readonly title: string;
  /** Optional batch step counter like "2/5" when the current batch has multiple steps. */
  readonly stepText?: string;
  /** Optional secondary preview label when callers supply one. */
  readonly nextText?: string;
  /** Concise right-hand action label for advancing or revealing text. */
  readonly actionLabel: string;
  /** Normalized 0..1 progress for the 2px top progress bar. */
  readonly progress: number;
}

/** Build structured progress copy and hairline ratio for the single-focus playback dock. */
export function describePlaybackProgress<E extends PlaybackSourceEvent>({
  beats,
  state,
  pendingStepCount,
}: PlaybackProgressInput<E>): PlaybackProgressSummary | null {
  const hasLocalWork = !state.activeSettled || pendingStepCount > 0;

  if (!hasLocalWork) return null;

  const batchStart = Math.min(Math.max(0, state.batchStartIndex), beats.length);
  const totalBatchSteps = Math.max(1, countPendingSteps(beats, batchStart));
  const currentStep = Math.min(totalBatchSteps, Math.max(1, totalBatchSteps - pendingStepCount));
  const stepText = totalBatchSteps > 1 ? `${String(currentStep)}/${String(totalBatchSteps)}` : undefined;
  const nextLabel = pendingStepCount > 0 ? nextBeatSpeakerLabel(beats, state.releasedCount) : undefined;

  if (!state.activeSettled) {
    const rawProgress = (currentStep - 0.35) / totalBatchSteps;

    return {
      title: nextLabel ?? "",
      stepText,
      actionLabel: pendingStepCount > 0 ? "继续" : "立即显示",
      progress: Math.min(0.92, Math.max(0.12, rawProgress)),
    };
  }

  return {
    title: nextLabel ?? "",
    stepText,
    actionLabel: "继续",
    progress: Math.min(1, Math.max(0.08, currentStep / totalBatchSteps)),
  };
}

export interface FeedClickGuardInput {
  readonly defaultPrevented: boolean;
  readonly button: number;
  readonly metaKey: boolean;
  readonly ctrlKey: boolean;
  readonly altKey: boolean;
  readonly shiftKey: boolean;
  readonly hasSelection: boolean;
  readonly interactiveTarget: boolean;
}

/** Return true only when a click inside the story feed is a clean advance gesture (not selection or control interaction). */
export function isCleanFeedAdvanceClick(input: FeedClickGuardInput): boolean {
  if (input.defaultPrevented || input.button !== 0) return false;

  if (input.metaKey || input.ctrlKey || input.altKey || input.shiftKey) return false;

  if (input.hasSelection || input.interactiveTarget) return false;

  return true;
}
