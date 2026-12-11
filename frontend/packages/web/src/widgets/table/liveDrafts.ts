import type { GameDraft, GameEvent, GameWorking } from "@fireside/api-client";
import { firstReadingBeat } from "@fireside/play-ui/story-playback";

/** The draft line of one seat: the first reading beat of the reply it is writing, or of a figure the GM voices. */
export interface LiveDraft extends GameDraft {
  /** Identifies the reply part this line shows; a new part restarts the line's reveal. */
  readonly part: number;
}

/** The live drafts of the AI turns in flight and how far the reader has seen each one. */
export interface LiveDraftState {
  readonly drafts: Readonly<Record<string, LiveDraft>>;
  /** Visible characters of each seat's draft the reader has seen; its committed event resumes there. */
  readonly shown: Readonly<Record<string, number>>;
  readonly parts: number;
}

export type LiveDraftAction =
  | { readonly type: "draft"; readonly draft: GameDraft }
  | {
    readonly type: "event";
    readonly event: Pick<GameEvent, "author_seat_id" | "kind" | "text"> & {
      readonly detail?: Pick<GameEvent["detail"], "voice">;
    };
  }
  | { readonly type: "working"; readonly working: Pick<GameWorking, "busy" | "seat_id"> }
  | { readonly type: "progress"; readonly seatId: string; readonly shown: number }
  | { readonly type: "consume"; readonly seatId: string }
  | { readonly type: "reset" };

export const NO_LIVE_DRAFTS: LiveDraftState = { drafts: {}, shown: {}, parts: 0 };

function without<T>(record: Readonly<Record<string, T>>, seatIds: readonly string[]): Readonly<Record<string, T>> {
  if (!seatIds.some((seatId) => seatId in record)) return record;

  return Object.fromEntries(Object.entries(record).filter(([seatId]) => !seatIds.includes(seatId)));
}

function draftOf(state: LiveDraftState, seatId: string): LiveDraft | undefined {
  return Object.hasOwn(state.drafts, seatId) ? state.drafts[seatId] : undefined;
}

/** Whether two lines of the same seat are the same speaker's: the seat itself, or one figure the GM voices. */
function sameSpeaker(draft: Pick<GameDraft, "field" | "voice">, field: string, voice: string | undefined): boolean {
  return draft.field === field && (draft.voice ?? "") === (voice ?? "");
}

/** Drop drafts that no committed event will take over, together with what the reader saw of them. */
function abandon(state: LiveDraftState, seatIds: readonly string[]): LiveDraftState {
  const drafts = without(state.drafts, seatIds);
  const shown = without(state.shown, seatIds);

  return drafts === state.drafts && shown === state.shown ? state : { ...state, drafts, shown };
}

/**
 * Track the live drafts of a table: one line per seat, capped at its first reading beat.
 *
 * A committed event replaces its author's draft and keeps the reader's progress for the hand-off when it continues
 * that draft. A draft that ends without such an event, as when the seat passes or its turn fails, is dropped with its
 * progress, so a later event never resumes from it.
 */
export function liveDraftsReducer(state: LiveDraftState, action: LiveDraftAction): LiveDraftState {
  switch (action.type) {
    case "draft": {
      const { draft } = action;
      const text = firstReadingBeat(draft.text);

      if (!text) return abandon(state, [draft.seat_id]);

      const previous = draftOf(state, draft.seat_id);
      const same = previous !== undefined && sameSpeaker(previous, draft.field, draft.voice);

      if (same && previous.text === text) return state;

      // The line grows while the seat writes on; any other text or voiced figure is a new reply part with a fresh reveal.
      const continues = same && text.startsWith(previous.text);
      const parts = continues ? state.parts : state.parts + 1;
      const part = continues ? previous.part : parts;
      const voiced = draft.voice ? { voice: draft.voice, doc: draft.doc ?? null } : {};

      return {
        drafts: { ...state.drafts, [draft.seat_id]: { seat_id: draft.seat_id, field: draft.field, text, part, ...voiced } },
        shown: continues ? state.shown : without(state.shown, [draft.seat_id]),
        parts,
      };
    }

    case "event": {
      const seatId = action.event.author_seat_id;
      const draft = seatId ? draftOf(state, seatId) : undefined;

      if (!seatId || !draft) return state;

      const { kind, text, detail } = action.event;
      const resumes = sameSpeaker(draft, kind, detail?.voice) && firstReadingBeat(text).startsWith(draft.text);
      const drafts = without(state.drafts, [seatId]);

      return { ...state, drafts, shown: resumes ? state.shown : without(state.shown, [seatId]) };
    }

    case "working": {
      const { busy, seat_id: working } = action.working;

      // Only the seat at work can still be writing; any other draft ended without its event.
      return abandon(state, Object.keys(state.drafts).filter((seatId) => !busy || seatId !== working));
    }

    case "progress": {
      const { seatId, shown } = action;

      if (!(seatId in state.drafts) || state.shown[seatId] === shown) return state;

      return { ...state, shown: { ...state.shown, [seatId]: shown } };
    }

    case "consume": {
      const shown = without(state.shown, [action.seatId]);

      return shown === state.shown ? state : { ...state, shown };
    }

    case "reset":
      return NO_LIVE_DRAFTS;
  }
}
