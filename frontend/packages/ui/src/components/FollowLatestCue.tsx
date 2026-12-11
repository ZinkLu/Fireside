import { useEffect, useState } from "react";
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

  const [prevAway, setPrevAway] = useState(away);
  const [lastVisible, setLastVisible] = useState({ text: liveText, attention });
  const [exitSnap, setExitSnap] = useState<{ text: string; attention: boolean } | null>(null);

  if (away && (lastVisible.text !== liveText || lastVisible.attention !== attention)) {
    setLastVisible({ text: liveText, attention });
  }

  if (away !== prevAway) {
    setPrevAway(away);

    if (away) {
      setExitSnap(null);
    } else if (!reduced) {
      setExitSnap(lastVisible);
    }
  }

  useEffect(() => {
    if (!exitSnap) return;

    const timer = setTimeout(() => { setExitSnap(null); }, EXIT_MS);

    return () => { clearTimeout(timer); };
  }, [exitSnap]);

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
