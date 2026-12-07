import type { ReactNode, Ref } from "react";
import { Icon } from "./Icon";

interface StartGameIconProps {
  ref?: Ref<HTMLSpanElement>;
  busy: boolean;
  disabled: boolean;
}

/**
 * Original Fireside hearth-and-open-book artwork, hand-drawn on a 24 × 24 grid
 * for the lobby launch action. The vector paths are the canonical source; they
 * are not derived from a stock, icon-font, or generated image asset.
 */
function StartGameIcon({ ref, busy, disabled }: StartGameIconProps) {
  const classes = [
    "fs-start-game-icon",
    busy ? "is-busy" : undefined,
    disabled ? "is-disabled" : undefined,
  ].filter(Boolean).join(" ");

  return (
    <span ref={ref} className={classes} aria-hidden="true">
      <span className="fs-start-game-icon__ring" />
      <svg className="fs-start-game-icon__artwork" viewBox="0 0 24 24" fill="none" focusable="false">
        <path
          className="fs-start-game-icon__book"
          d="M3.25 14.25c3.3-.65 6.25.15 8.75 2.4 2.5-2.25 5.45-3.05 8.75-2.4v5.55c-3.3-.65-6.25.15-8.75 2.35-2.5-2.2-5.45-3-8.75-2.35v-5.55Z"
        />
        <path
          className="fs-start-game-icon__flame"
          d="M12.15 2.1c.35 3.2-3.6 4.9-3.6 8.3a3.45 3.45 0 0 0 6.9 0c0-1.8-.85-3.45-2.05-4.75.1 1.85-.8 2.85-1.7 3.4.35-2.75 1.55-4.65.45-6.95Z"
        />
        <path
          className="fs-start-game-icon__ember"
          d="M12 10.35c.1 1.15-.95 1.85-.95 2.8a.95.95 0 0 0 1.9 0c0-.95-.45-1.85-.95-2.8Z"
        />
      </svg>
    </span>
  );
}

export interface StartGameButtonProps {
  loading?: boolean;
  disabled?: boolean;
  title?: string;
  className?: string;
  /** Emblem geometry supplies the launch transition's origin. */
  crestRef?: Ref<HTMLSpanElement>;
  onClick?: () => void;
  children: ReactNode;
}

/** Lobby-only launch button; shares ceremonial geometry without reusing dice artwork or motion. */
export function StartGameButton({
  loading = false,
  disabled = false,
  title,
  className,
  crestRef,
  onClick,
  children,
}: StartGameButtonProps) {
  const classes = [
    "fs-d20-btn",
    "fs-d20-btn--primary",
    "fs-d20-btn--lg",
    "fs-start-game-btn",
    className,
  ].filter(Boolean).join(" ");

  return (
    <button
      type="button"
      className={classes}
      title={title}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      onClick={onClick}
    >
      <span className="fs-d20-btn__content">
        <StartGameIcon ref={crestRef} busy={loading} disabled={disabled && !loading} />
        <span className="fs-d20-btn__text">{children}</span>
        <span className="fs-d20-btn__arrow" aria-hidden="true">
          <Icon name="arrow" size={15} />
        </span>
      </span>
    </button>
  );
}
