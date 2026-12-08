import type { GameEvent } from "@fireside/api-client";

interface ReleasedBeat {
  readonly beatId: string;
  readonly event: { readonly raw: GameEvent };
}

type StoryItem = Pick<GameEvent, "kind" | "seq">;

const STORY_KINDS = new Set(["narration", "speech", "action", "roll", "scene"]);

/** A new line or a new scene opens a moment; rolls and cues released together with a line belong to it. */
const MOMENT_KINDS = new Set(["narration", "speech", "action", "scene"]);

const isStory = (event: StoryItem) => STORY_KINDS.has(event.kind);

/** The last line or scene before `seq`; clues laid on the table after it belong to the moment at `seq`. */
function momentStart(history: readonly StoryItem[], released: readonly ReleasedBeat[], seq: number): number {
  for (let index = released.length - 1; index >= 0; index -= 1) {
    const raw = released[index].event.raw;

    if (raw.seq < seq && MOMENT_KINDS.has(raw.kind)) return raw.seq;
  }

  for (let index = history.length - 1; index >= 0; index -= 1) {
    const event = history[index];

    if (event.seq < seq && MOMENT_KINDS.has(event.kind)) return event.seq;
  }

  return 0;
}

/** Pick from released content only; queued events must never move the visual view ahead. */
export function immersiveFocus(history: readonly GameEvent[], released: readonly ReleasedBeat[]) {
  const beat = [...released].reverse().find((item) => isStory(item.event.raw));
  const event = beat?.event.raw ?? [...history].reverse().find(isStory);

  return {
    event,
    beatId: beat?.beatId,
    cursorSeq: released.at(-1)?.event.raw.seq ?? history.at(-1)?.seq ?? 0,
    momentSeq: event ? momentStart(history, released, event.seq) : 0,
  };
}

export type ImmersiveFocus = ReturnType<typeof immersiveFocus>;

/**
 * Public clues laid on the table during the focused moment stay on stage with it.
 *
 * The GM hands a clue over before the narration that follows it commits, so the clue precedes its own line.
 */
export function staysOnStage(focus: Pick<ImmersiveFocus, "momentSeq">, event: StoryItem): boolean {
  return event.kind === "reveal" && event.seq > focus.momentSeq;
}

/** Whether a feed line is the focused beat itself. Pass `beatId` for a released paragraph. */
export function isFocus(focus: Pick<ImmersiveFocus, "event" | "beatId">, event: Pick<GameEvent, "id">, beatId?: string): boolean {
  return beatId === undefined ? focus.beatId === undefined && event.id === focus.event?.id : beatId === focus.beatId;
}

/**
 * Whether the immersive view hides a feed line: everything before the focused beat leaves the stage except
 * the clues of its moment. Pass `beatId` for a released paragraph so earlier paragraphs of the focus leave too.
 */
export function offStage(focus: ImmersiveFocus, event: Pick<GameEvent, "id" | "kind" | "seq">, beatId?: string): boolean {
  if (staysOnStage(focus, event)) return false;

  const seq = focus.event?.seq ?? 0;

  return beatId === undefined ? event.id !== focus.event?.id && event.seq < seq : beatId !== focus.beatId && event.seq <= seq;
}
