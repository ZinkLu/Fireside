import { Icon } from "./Icon";
import "../styles/latest-cue.css";

export interface FollowLatestCueProps {
  away: boolean;
  unread?: number;
  attention?: boolean;
  label?: string;
  className?: string;
  onJump: () => void;
}

export function FollowLatestCue({ away, unread = 0, attention = false, label = "回到最新", className = "", onJump }: FollowLatestCueProps) {
  if (!away) return null;
  const text = attention ? "轮到你了" : label !== "回到最新" ? label : unread > 0 ? `${String(unread)} 条新内容` : label;

  return <button type="button" className={`fs-latest-cue ${className}`.trim()} aria-label={text === "回到最新" ? text : `${text}，回到最新`} onClick={onJump}>
    <Icon name="arrow" size={14} /><span>{text}</span>
  </button>;
}
