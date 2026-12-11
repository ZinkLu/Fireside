import type { CSSProperties, ReactNode } from "react";

interface SeatStyle extends CSSProperties {
  "--seat": string;
}

/** List container for SeatCard items. */
export function SeatList({ children, "aria-label": ariaLabel, className }: { children: ReactNode; "aria-label"?: string; className?: string }) {
  return <ul className={className ? `fs-seat-list ${className}` : "fs-seat-list"} aria-label={ariaLabel}>{children}</ul>;
}

export interface SeatCardProps {
  avatar: ReactNode;
  name: ReactNode;
  /** Optional inline tag next to the seat name (for example the current viewer). */
  badge?: ReactNode;
  /** Secondary line showing role, occupant or summary. */
  subtitle?: ReactNode;
  /** Right-aligned assignment control or action buttons. */
  control?: ReactNode;
  /** Full-width secondary area below the header row (model picker, invite link, error banner). */
  secondary?: ReactNode;
  /** Highlight this row as the current player's seat. */
  highlight?: boolean;
  /** Dim this row when the character is off-scene. */
  dimmed?: boolean;
  /** Tighter spacing for narrow table sidebars. */
  compact?: boolean;
  /** Optional CSS `--seat` color. */
  seatColor?: string;
  className?: string;
}

/** Unified seat row for both the pre-game lobby and in-game table sidebars. */
export function SeatCard({
  avatar,
  name,
  badge,
  subtitle,
  control,
  secondary,
  highlight = false,
  dimmed = false,
  compact = false,
  seatColor,
  className,
}: SeatCardProps) {
  const classes = [
    "fs-seat-card",
    compact ? "fs-seat-card--compact" : undefined,
    highlight ? "is-highlight" : undefined,
    dimmed ? "is-dimmed" : undefined,
    className,
  ].filter(Boolean).join(" ");

  const seatStyle: SeatStyle | undefined = seatColor ? { "--seat": seatColor } : undefined;

  return (
    <li
      data-testid="seat-card" className={classes}
      style={seatStyle}
    >
      <div className="fs-seat-card__top">
        <div className="fs-seat-card__avatar">{avatar}</div>
        <div className="fs-seat-card__who">
          <div data-testid="seat-card-name" className="fs-seat-card__name">
            <strong>{name}</strong>
            {badge}
          </div>
          {subtitle ? <small className="fs-seat-card__sub">{subtitle}</small> : null}
        </div>
        {control ? <div className="fs-seat-card__control">{control}</div> : null}
      </div>
      {secondary ? <div className="fs-seat-card__secondary">{secondary}</div> : null}
    </li>
  );
}
