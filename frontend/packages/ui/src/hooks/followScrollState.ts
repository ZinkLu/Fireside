export interface FollowScrollPosition {
  top: number;
  gap: number;
  clientHeight: number;
  scrollHeight: number;
}

export function followScrollIntent(previous: FollowScrollPosition, current: FollowScrollPosition, nearBottom: number): "follow" | "away" | "none" {
  if (current.gap <= 1 || (current.top > previous.top && current.gap <= nearBottom)) return "follow";

  if (current.top < previous.top) {
    const clamped = current.scrollHeight < previous.scrollHeight || current.clientHeight !== previous.clientHeight;

    return clamped ? "none" : "away";
  }

  return "none";
}
