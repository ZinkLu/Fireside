import { useState, type CSSProperties } from "react";

interface SeatStyle extends CSSProperties {
  "--seat": string;
}

export interface AvatarProps {
  name: string;
  src?: string | null;
  /** Override the fallback character when no portrait image is shown. */
  initial?: string;
  size?: "xs" | "sm" | "md" | "lg" | "xl";
  circle?: boolean;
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
  /** Native image loading hint. */
  loading?: "eager" | "lazy";
  className?: string;
}

/** Unified character, GM and player avatar with portrait fallback and turn states. */
export function Avatar({
  name,
  src,
  initial,
  size = "md",
  circle = false,
  tone = "seat",
  seatColor,
  turn = false,
  up = false,
  away = false,
  online = false,
  loading,
  className,
}: AvatarProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const showImage = tone !== "gm" && Boolean(src) && failedSrc !== src;
  const fallback = tone === "gm" ? "GM" : (initial ?? (name.trim().slice(0, 1) || "?"));

  const classes = [
    "fs-avatar",
    `fs-avatar--${size}`,
    circle ? "fs-avatar--circle" : undefined,
    tone === "gm" ? "fs-avatar--gm" : tone === "empty" ? "fs-avatar--empty" : undefined,
    turn ? "is-turn" : up ? "is-up" : undefined,
    away ? "is-away" : undefined,
    className,
  ].filter(Boolean).join(" ");

  const seatStyle: SeatStyle | undefined = seatColor ? { "--seat": seatColor } : undefined;

  return (
    <span
      data-testid="avatar" className={classes}
      style={seatStyle}
      role="img"
      aria-label={name}
    >
      {showImage && src ? (
        <img
          src={src}
          alt=""
          loading={loading}
          decoding="async"
          onError={() => { setFailedSrc(src); }}
        />
      ) : (
        <span data-testid="avatar-char" className="fs-avatar__char" aria-hidden="true">{fallback}</span>
      )}
      {online ? <span className="fs-avatar__presence" aria-hidden="true" /> : null}
    </span>
  );
}
