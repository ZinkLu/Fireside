/** Pure FIFO queue and manual press-and-fling session state for RollStageOverlay. */
import type { RollComparator, RollData } from "../components/rollCheckModel";

export interface RollStageEntry {
  readonly id: string;
  readonly roll: RollData;
  readonly actor?: string;
  /** Optional DOM element ID of the target feed item / RollCard to collapse directly into. */
  readonly targetElementId?: string;
}

export interface RollGrabPreview {
  readonly id: string;
  readonly formula: string;
  readonly actor?: string;
  readonly reason?: string;
  readonly target?: number | null;
  readonly comparator?: RollComparator;
  readonly startX: number;
  readonly startY: number;
  /** Called once when the player releases the grabbed dice to fire the authoritative roll. */
  readonly onCommit: () => void;
}

export interface ManualRollSession {
  readonly preview: RollGrabPreview;
  readonly committed: boolean;
  readonly boundEntry: RollStageEntry | null;
}

export interface RollStageState {
  readonly viewKey: string;
  readonly seenIds: readonly string[];
  readonly queue: readonly RollStageEntry[];
  readonly manual: ManualRollSession | null;
}

export function createInitialRollStageState(viewKey: string): RollStageState {
  return { viewKey, seenIds: [], queue: [], manual: null };
}

/** Pure reconciliation of newly released live roll entries into the stage queue or active manual throw. */
export function reconcileRollStage(
  state: RollStageState,
  viewKey: string,
  liveRolls: readonly RollStageEntry[],
  reducedMotion: boolean,
): RollStageState {
  const base = state.viewKey === viewKey ? state : createInitialRollStageState(viewKey);
  const seenSet = new Set(base.seenIds);
  const added: RollStageEntry[] = [];

  for (const entry of liveRolls) {
    if (!seenSet.has(entry.id)) {
      seenSet.add(entry.id);
      added.push(entry);
    }
  }

  if (added.length === 0) {
    return base === state ? state : base;
  }

  let nextManual = base.manual;
  let remaining = added;

  // Bind the first arriving roll directly into an already-released manual throw instead of double-playing.
  if (nextManual && nextManual.committed && !nextManual.boundEntry && remaining.length > 0) {
    nextManual = { ...nextManual, boundEntry: remaining[0] };
    remaining = remaining.slice(1);
  }

  return {
    viewKey,
    seenIds: [...base.seenIds, ...added.map((entry) => entry.id)],
    queue: reducedMotion ? base.queue : [...base.queue, ...remaining],
    manual: nextManual,
  };
}

/** Start a manual press-and-hold grab session. */
export function startManualRollGrab(state: RollStageState, preview: RollGrabPreview): RollStageState {
  return {
    ...state,
    manual: { preview, committed: false, boundEntry: null },
  };
}

/** Mark the active manual grab as released so incoming server roll events bind to it. */
export function commitManualRollGrab(state: RollStageState): RollStageState {
  if (!state.manual || state.manual.committed) return state;

  return {
    ...state,
    manual: { ...state.manual, committed: true },
  };
}

/** Cancel an active manual grab (or abort on server error). */
export function cancelManualRollGrab(state: RollStageState): RollStageState {
  if (!state.manual) return state;

  return {
    ...state,
    manual: null,
  };
}

/** Complete the active stage (either manual session or head of the FIFO queue). */
export function completeActiveRollStage(state: RollStageState): RollStageState {
  if (state.manual) {
    return { ...state, manual: null };
  }

  if (state.queue.length === 0) return state;

  return {
    ...state,
    queue: state.queue.slice(1),
  };
}
