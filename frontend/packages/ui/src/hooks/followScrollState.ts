export interface FollowScrollPosition {
  top: number;
  gap: number;
  clientHeight: number;
  scrollHeight: number;
}

const DEFAULT_AWAY_GAP_PX = 40;
const MIN_SMOOTH_MS = 260;
const MAX_SMOOTH_MS = 440;

export function followScrollIntent(
  previous: FollowScrollPosition,
  current: FollowScrollPosition,
  nearBottom: number,
  awayGap = DEFAULT_AWAY_GAP_PX,
): "follow" | "away" | "none" {
  const maxScroll = Math.max(0, current.scrollHeight - current.clientHeight);

  if (maxScroll <= 1) return "follow";

  if (current.gap <= 1 || (current.top > previous.top && current.gap <= nearBottom)) return "follow";

  if (current.top < previous.top) {
    const clamped = current.scrollHeight < previous.scrollHeight || current.clientHeight !== previous.clientHeight;

    if (clamped) return "none";

    return current.gap >= Math.min(awayGap, nearBottom) ? "away" : "none";
  }

  return "none";
}

/** Scale jump-to-bottom animation duration smoothly with travel distance. */
export function smoothScrollDuration(distance: number): number {
  if (distance <= 2) return 0;

  return Math.round(Math.min(MAX_SMOOTH_MS, Math.max(MIN_SMOOTH_MS, 220 + distance * 0.14)));
}

/** Quartic ease-out curve for crisp start and gentle landing at the latest entry. */
export function smoothScrollEase(progress: number): number {
  const clamped = Math.min(1, Math.max(0, progress));

  return 1 - (1 - clamped) ** 4;
}
