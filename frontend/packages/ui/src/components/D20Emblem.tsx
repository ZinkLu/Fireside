import type { CSSProperties, PointerEvent, ReactNode, Ref } from "react";
import { Icon } from "./Icon";

interface D20SizeStyle extends CSSProperties {
  "--d20-size": string;
  "--d20-socket-size": string;
}

export interface D20EmblemProps {
  /** Optional ref to measure the emblem's viewport geometry (for example as a transition origin). */
  ref?: Ref<HTMLSpanElement>;
  /** Render inside a recessed obsidian circular socket with a subtle resonance halo. */
  framed?: boolean;
  outline?: boolean;
  /** Play the continuous ordered 3D tremor without requiring hover. */
  breathing?: boolean;
  /** Enable direct hover triggering when rendered standalone (outside a `.fs-d20-trigger` parent). */
  hoverable?: boolean;
  /** Play the continuous 3D busy spin (overrides hover/breathing). */
  busy?: boolean;
  /** Muted monochrome appearance for disabled controls. */
  disabled?: boolean;
  /** Override the D20 glyph size in CSS pixels (socket scales proportionally when framed). */
  size?: number;
  className?: string;
  style?: CSSProperties;
}

/** Three-layer pure-CSS preserve-3d D20 icosahedron with depth parallax and an ordered tremor. */
export function D20Emblem({
  ref,
  framed = false,
  outline = false,
  breathing = false,
  hoverable = false,
  busy = false,
  disabled = false,
  size,
  className,
  style,
}: D20EmblemProps) {
  const classes = [
    "fs-d20-emblem",
    outline && "fs-d20-emblem--outline",
    framed ? "is-framed" : undefined,
    breathing ? "is-breathing" : undefined,
    hoverable ? "is-hoverable" : undefined,
    busy ? "is-busy" : undefined,
    disabled ? "is-disabled" : undefined,
    className,
  ].filter(Boolean).join(" ");

  const mergedStyle: D20SizeStyle | CSSProperties | undefined = size !== undefined
    ? {
        "--d20-size": `${String(size)}px`,
        "--d20-socket-size": `${String(Math.round(size * 1.5))}px`,
        ...style,
      }
    : style;

  return (
    <span ref={ref} data-testid="dice-emblem" data-framed={framed || undefined} data-breathing={breathing || undefined} data-busy={busy || undefined} className={classes} style={mergedStyle} aria-hidden="true">
      {framed ? <span data-testid="d20-emblem-ring" className="fs-d20-emblem__ring" /> : null}
      <span data-testid="d20-emblem-cube" className="fs-d20-emblem__cube">
        <svg className="fs-d20-emblem__layer fs-d20-emblem__back" viewBox="0 0 24 24" fill="none">
          <polygon
            className="fs-d20-emblem__back-shell"
            points="12,2.2 20.5,7.1 20.5,16.9 12,21.8 3.5,16.9 3.5,7.1"
          />
          <path
            className="fs-d20-emblem__back-struts"
            d="M12 2.2L17.2 15.3M12 2.2L6.8 15.3M20.5 16.9L3.5 16.9"
          />
        </svg>
        <svg className="fs-d20-emblem__layer fs-d20-emblem__mid" viewBox="0 0 24 24" fill="none">
          <polygon
            data-testid="d20-emblem-body" className="fs-d20-emblem__body"
            points="12,2.2 20.5,7.1 20.5,16.9 12,21.8 3.5,16.9 3.5,7.1"
          />
          <path
            className="fs-d20-emblem__facets"
            d="M12 2.2V6.4M20.5 7.1L12 6.4M3.5 7.1L12 6.4M20.5 7.1L17.2 15.3M3.5 7.1L6.8 15.3M20.5 16.9L17.2 15.3M3.5 16.9L6.8 15.3M12 21.8L17.2 15.3M12 21.8L6.8 15.3"
          />
        </svg>
        <svg className="fs-d20-emblem__layer fs-d20-emblem__front" viewBox="0 0 24 24" fill="none">
          <polygon
            data-testid="d20-emblem-core" className="fs-d20-emblem__core"
            points="12,6.4 17.2,15.3 6.8,15.3"
          />
          <polygon
            className="fs-d20-emblem__glint"
            points="12,10.5 13.1,12.3 12,14.1 10.9,12.3"
          />
        </svg>
      </span>
    </span>
  );
}

export interface D20ActionButtonProps {
  /** Primary accent fill (ceremonial CTA) vs secondary obsidian surface. */
  variant?: "primary" | "secondary";
  /** Compact height for inline cards (md) vs full ceremonial launch bar (lg). */
  size?: "md" | "lg";
  /** Continuously animate the framed D20 emblem without requiring hover. */
  breathing?: boolean;
  /** Play the 3D busy spin and disable pointer activation while in flight. */
  loading?: boolean;
  disabled?: boolean;
  /** Render the trailing directional arrow (used on ceremonial launch actions). */
  showArrow?: boolean;
  /** Optional ref to measure the framed D20 emblem geometry. */
  crestRef?: Ref<HTMLSpanElement>;
  title?: string;
  className?: string;
  onPointerDown?: (event: PointerEvent<HTMLButtonElement>) => void;
  onClick?: () => void;
  children: ReactNode;
}

/** Ceremonial action button pairing a recessed framed D20 emblem with a primary/secondary label. */
export function D20ActionButton({
  variant = "primary",
  size = "lg",
  breathing = false,
  loading = false,
  disabled = false,
  showArrow = false,
  crestRef,
  title,
  className,
  onPointerDown,
  onClick,
  children,
}: D20ActionButtonProps) {
  const classes = [
    "fs-d20-btn",
    `fs-d20-btn--${variant}`,
    `fs-d20-btn--${size}`,
    "fs-d20-trigger",
    className,
  ].filter(Boolean).join(" ");

  return (
    <button
      type="button"
      className={classes}
      title={title}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      onPointerDown={onPointerDown}
      onClick={onClick}
    >
      <span className="fs-d20-btn__content">
        <D20Emblem
          ref={crestRef}
          framed
          breathing={breathing && !loading && !disabled}
          busy={loading}
          disabled={disabled && !loading}
        />
        <span className="fs-d20-btn__text">{children}</span>
        {showArrow ? (
          <span className="fs-d20-btn__arrow" aria-hidden="true">
            <Icon name="arrow" size={15} />
          </span>
        ) : null}
      </span>
    </button>
  );
}
