/** Queue and manual press-and-fling lifecycle controller for the full-screen RollStageOverlay. */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  cancelManualRollGrab,
  commitManualRollGrab,
  completeActiveRollStage,
  createInitialRollStageState,
  reconcileRollStage,
  startManualRollGrab,
  type ManualRollSession,
  type RollGrabPreview,
  type RollStageEntry,
  type RollStageState,
} from "./rollStageState";
import { useReducedMotion, useSnapshotState } from "@fireside/ui";

export type { ManualRollSession, RollGrabPreview, RollStageEntry, RollStageState };

export interface UseRollStageOptions {
  /** Scope identifier (e.g. gameId + view); resets seen/queue state on change. */
  readonly viewKey: string;
  /** Visible live rolls only (never historical rolls loaded before the session baseline). */
  readonly liveRolls: readonly RollStageEntry[];
}

export interface RollStageController {
  /** Currently performing full-screen auto-thrown roll, or null when idle or in manual grab mode. */
  readonly active: RollStageEntry | null;
  /** Active manual press-and-fling session (grabbed / in-flight / awaiting server binding / revealing). */
  readonly manual: ManualRollSession | null;
  /** True whenever either a manual grab/throw or an auto-thrown roll overlay is mounted. */
  readonly open: boolean;
  /** True while the specified roll id is currently performing or queued for the full-screen stage. */
  readonly isStaging: (id: string) => boolean;
  /** ID of the roll that just landed into its feed card (for a brief settle highlight). */
  readonly landedId: string | null;
  /** Begin holding dice under the cursor for a manual wrist-fling throw. */
  readonly beginGrab: (preview: RollGrabPreview) => void;
  /** Called by RollStageOverlay on pointer release to mark committed and invoke preview.onCommit(). */
  readonly commitGrab: () => void;
  /** Cancel an uncommitted grab or dismiss on submission error. */
  readonly cancelGrab: () => void;
  /** Complete the active full-screen performance and reveal its landed feed card. */
  readonly completeActive: () => void;
  /** Manually enqueue an ad-hoc roll demonstration (e.g. replay buttons or component gallery). */
  readonly triggerDemo: (entry: RollStageEntry) => void;
}

/** Coordinate live rolls and manual press-and-fling throws with the full-screen dice tray stage. */
export function useRollStage({ viewKey, liveRolls }: UseRollStageOptions): RollStageController {
  const reducedMotion = useReducedMotion();
  const [state, updateRolls] = useSnapshotState<RollStageState>(() => createInitialRollStageState(viewKey));
  const [landedId, setLandedId] = useState<string | null>(null);
  const landedTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const reconciled = reconcileRollStage(state, viewKey, liveRolls, reducedMotion);

  useLayoutEffect(() => {
    if (reconciled !== state) updateRolls(previous => reconcileRollStage(previous, viewKey, liveRolls, reducedMotion));
  }, [state, reconciled, viewKey, liveRolls, reducedMotion, updateRolls]);

  useEffect(() => () => { clearTimeout(landedTimer.current); }, []);

  const manual = reconciled.manual;
  const active = manual ? manual.boundEntry : (reconciled.queue.at(0) ?? null);
  const open = Boolean(manual ?? active);

  const activeRef = useRef<{ manual: ManualRollSession | null; head: RollStageEntry | null }>({
    manual,
    head: reconciled.queue.at(0) ?? null,
  });

  useLayoutEffect(() => {
    activeRef.current = { manual, head: reconciled.queue.at(0) ?? null };
  }, [manual, reconciled.queue]);

  const stagingIds = useMemo(() => {
    const ids = new Set(reconciled.queue.map((entry) => entry.id));

    if (manual?.boundEntry) ids.add(manual.boundEntry.id);

    return ids;
  }, [manual, reconciled.queue]);

  const isStaging = useCallback((id: string) => stagingIds.has(id), [stagingIds]);

  const beginGrab = useCallback((preview: RollGrabPreview) => {
    updateRolls((previous) => startManualRollGrab(previous, preview));
  }, [updateRolls]);

  const commitGrab = useCallback(() => {
    const current = activeRef.current.manual;

    if (!current || current.committed) return;
    updateRolls(commitManualRollGrab);
    current.preview.onCommit();
  }, [updateRolls]);

  const cancelGrab = useCallback(() => {
    updateRolls(cancelManualRollGrab);
  }, [updateRolls]);

  const completeActive = useCallback(() => {
    const { manual: currentManual, head } = activeRef.current;
    const finishedId = currentManual ? currentManual.boundEntry?.id : head?.id;

    if (!currentManual && !head) return;
    updateRolls(completeActiveRollStage);

    if (finishedId) {
      setLandedId(finishedId);
      clearTimeout(landedTimer.current);
      landedTimer.current = setTimeout(() => { setLandedId(null); }, 560);
    }
  }, [updateRolls]);

  const triggerDemo = useCallback((entry: RollStageEntry) => {
    updateRolls((previous) => ({
      ...previous,
      seenIds: previous.seenIds.includes(entry.id) ? previous.seenIds : [...previous.seenIds, entry.id],
      queue: [...previous.queue, entry],
    }));
  }, [updateRolls]);

  return {
    active,
    manual,
    open,
    isStaging,
    landedId,
    beginGrab,
    commitGrab,
    cancelGrab,
    completeActive,
    triggerDemo,
  };
}
