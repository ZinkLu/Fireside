import { useSnapshotState } from "../hooks/useSnapshotState";
import { useEffect, useLayoutEffect } from "react";
import { useReducedMotion } from "../hooks/useReducedMotion";
import { Icon } from "./Icon";
import "../styles/latest-cue.css";

const EXIT_MS = 190;

export interface FollowLatestCueProps {
  away: boolean;
  unread?: number;
  attention?: boolean;
  label?: string;
  className?: string;
  onJump: () => void;
}

export function FollowLatestCue({
  away,
  unread = 0,
  attention = false,
  label = "回到最新",
  className = "",
  onJump,
}: FollowLatestCueProps) {
  const reduced = useReducedMotion();

  const liveText = attention
    ? "轮到你了"
    : label !== "回到最新"
      ? label
      : unread > 0
        ? `${String(unread)} 条新内容`
        : label;

  const [lastVisible, updateVisible] = useSnapshotState<{ text: string; attention: boolean } | null>(() => null);
  useLayoutEffect(() => {
    if (away) updateVisible(previous => previous?.text === liveText && previous.attention === attention ? previous : { text: liveText, attention });
  }, [away, liveText, attention, updateVisible]);
  useEffect(() => {
    if (away || !lastVisible) return;
    const timer = setTimeout(() => { updateVisible(() => null); }, reduced ? 0 : EXIT_MS);

    return () => { clearTimeout(timer); };
  }, [away, lastVisible, reduced, updateVisible]);

  const exitSnap = !away && !reduced ? lastVisible : null;

  if (!away && !exitSnap) return null;

  const isLeaving = !away && exitSnap !== null;
  const displayText = isLeaving ? exitSnap.text : liveText;
  const displayAttention = isLeaving ? exitSnap.attention : attention;

  const classes = [
    "fs-latest-cue",
    displayAttention ? "fs-latest-cue--attention" : undefined,
    isLeaving ? "is-leaving" : "is-entering",
    className || undefined,
  ].filter(Boolean).join(" ");

  return (
    <button
      type="button"
      data-testid="latest-cue" className={classes}
      aria-label={displayText === "回到最新" ? displayText : `${displayText}，回到最新`}
      aria-hidden={isLeaving || undefined}
      tabIndex={isLeaving ? -1 : undefined}
      onClick={onJump}
    >
      {displayAttention ? <span className="fs-latest-cue__dot" aria-hidden="true" /> : null}
      <span>{displayText}</span>
      <Icon name="arrow" size={13} />
    </button>
  );
}
