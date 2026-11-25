import type { CSSProperties, Ref } from "react";

interface D20SizeStyle extends CSSProperties {
  "--d20-size": string;
  "--d20-socket-size": string;
}

export interface D20EmblemProps {
  /** Optional ref to measure the emblem's viewport geometry (for example as a transition origin). */
  ref?: Ref<HTMLSpanElement>;
  /** Render inside a recessed obsidian circular socket with a subtle resonance halo. */
  framed?: boolean;
  /** Play the continuous 3D breathing micro-tremor without requiring hover. */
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

/** Three-layer pure-CSS preserve-3d D20 icosahedron with depth parallax and breathing micro-tremor. */
export function D20Emblem({
  ref,
  framed = false,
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
    <span ref={ref} className={classes} style={mergedStyle} aria-hidden="true">
      {framed ? <span className="fs-d20-emblem__ring" /> : null}
      <span className="fs-d20-emblem__cube">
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
            className="fs-d20-emblem__body"
            points="12,2.2 20.5,7.1 20.5,16.9 12,21.8 3.5,16.9 3.5,7.1"
          />
          <path
            className="fs-d20-emblem__facets"
            d="M12 2.2V6.4M20.5 7.1L12 6.4M3.5 7.1L12 6.4M20.5 7.1L17.2 15.3M3.5 7.1L6.8 15.3M20.5 16.9L17.2 15.3M3.5 16.9L6.8 15.3M12 21.8L17.2 15.3M12 21.8L6.8 15.3"
          />
        </svg>
        <svg className="fs-d20-emblem__layer fs-d20-emblem__front" viewBox="0 0 24 24" fill="none">
          <polygon
            className="fs-d20-emblem__core"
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
