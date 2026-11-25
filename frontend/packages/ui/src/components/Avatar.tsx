import { useState, type CSSProperties } from "react";

export interface AvatarProps {
  name: string;
  src?: string | null;
  /** Override the fallback character when no portrait image is shown. */
  initial?: string;
  size?: "xs" | "sm" | "md" | "lg" | "xl";
  shape?: "rounded" | "circle";
  tone?: "seat" | "gm" | "empty";
  /** CSS color value (for example `var(--seat-1)`) applied to `--seat`. */
  seatColor?: string;
  /** Active speaker turn highlight. */
  turn?: boolean;
  /** Another participant's active turn outline. */
  up?: boolean;
  /** Dimmed off-scene state. */
  away?: boolean;
  /** Show a subtle online presence dot. */
  online?: boolean;
  className?: string;
}

/** Unified character, GM and player avatar with portrait fallback and turn states. */
export function Avatar({
  name,
  src,
  initial,
  size = "md",
  shape = "rounded",
  tone = "seat",
  seatColor,
  turn = false,
  up = false,
  away = false,
  online = false,
  className,
}: AvatarProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const showImage = tone !== "gm" && Boolean(src) && failedSrc !== src;
  const fallback = tone === "gm" ? "GM" : (initial ?? (name.trim().slice(0, 1) || "?"));

  const classes = [
    "fs-avatar",
    `fs-avatar--${size}`,
    shape === "circle" ? "fs-avatar--circle" : undefined,
    tone === "gm" ? "fs-avatar--gm" : tone === "empty" ? "fs-avatar--empty" : undefined,
    turn ? "is-turn" : up ? "is-up" : undefined,
    away ? "is-away" : undefined,
    className,
  ].filter(Boolean).join(" ");

  return (
    <span
      className={classes}
      style={seatColor ? { "--seat": seatColor } as CSSProperties : undefined}
      role="img"
      aria-label={name}
    >
      {showImage && src ? (
        <img
          src={src}
          alt=""
          onError={() => { setFailedSrc(src); }}
        />
      ) : (
        <span className="fs-avatar__char" aria-hidden="true">{fallback}</span>
      )}
      {online ? <span className="fs-avatar__presence" aria-hidden="true" /> : null}
    </span>
  );
}
