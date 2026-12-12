import { useId, useMemo, type CSSProperties } from "react";
import { renderGlyphBody, type GlyphName } from "./iconGlyphs";

export type IconName = GlyphName | "flame" | "dice" | "d10";

export type IconWeight = "regular" | "fill" | "light" | "bold" | "duotone";

export interface IconProps {
  name: IconName;
  size?: number;
  weight?: IconWeight;
  className?: string;
  style?: CSSProperties;
}

/** Two-layer Fireside flame mark. */
function FiresideFlame({
  size,
  weight,
  className,
  style,
}: {
  size: number;
  weight: IconWeight;
  className: string;
  style?: CSSProperties;
}) {
  const outer =
    "M137.4 25.6C133.2 21.8 126.6 24.4 126 30.1C123.6 54.6 106.8 74.2 91.6 90.4C86.2 96.2 81.4 101.8 77.6 107.6C75.5 99.6 74.7 91.2 75.5 82.8C76 77.4 69.8 74.4 65.8 78.1C47.5 95.1 36 119.4 36 146C36 196.8 77.2 236 128 236C178.8 236 220 196.8 220 146C220 96.8 179.4 63.4 137.4 25.6Z";

  const inner =
    "M128 214C102.6 214 82 194.2 82 169C82 152.2 91.4 137.6 105.6 128.4C108.9 126.2 113.3 128.8 113.1 132.8C112.6 141.6 116 149.4 122.4 154.6C125.1 156.8 129.1 155.1 129.6 151.7C131.6 138.2 138.8 125.6 149.4 117.6C152.6 115.2 157.2 117.2 157.8 121.1C159.4 131.6 174 146.8 174 169C174 194.2 153.4 214 128 214Z";

  if (weight === "fill") {
    return (
      <svg
        className={`${className} fs-icon--custom`}
        style={{ width: size, height: size, ...style }}
        viewBox="0 0 256 256"
        fill="none"
        aria-hidden="true"
      >
        <path d={outer} fill="currentColor" />
        <path d={inner} fill="var(--bg-base)" opacity="0.34" />
      </svg>
    );
  }

  const strokeWidth = weight === "bold" ? 20 : weight === "light" ? 13 : 16;

  return (
    <svg
      className={`${className} fs-icon--custom`}
      style={{ width: size, height: size, ...style }}
      viewBox="0 0 256 256"
      fill="none"
      aria-hidden="true"
    >
      {weight === "duotone" ? (
        <>
          <path d={outer} fill="currentColor" opacity="0.22" />
          <path d={inner} fill="currentColor" opacity="0.28" />
        </>
      ) : null}
      <path
        d={outer}
        fill="none"
        stroke="currentColor"
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d={inner}
        fill="none"
        stroke="currentColor"
        strokeWidth={Math.max(12, strokeWidth - 2)}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** Geometric polyhedron marks for d20 ("dice") and d10 without WebGL dependencies. */
function PolyhedronMark({
  sides,
  size,
  weight,
  className,
  style,
}: {
  sides: 10 | 20;
  size: number;
  weight: IconWeight;
  className: string;
  style?: CSSProperties;
}) {
  const strokeWidth = weight === "bold" ? 1.8 : weight === "light" ? 1.25 : 1.5;
  const filled = weight === "fill";
  const duotone = weight === "duotone";

  if (sides === 10) {
    return (
      <svg
        className={`${className} fs-icon--custom`}
        style={{ width: size, height: size, ...style }}
        viewBox="0 0 24 24"
        fill="none"
        aria-hidden="true"
      >
        {filled || duotone ? (
          <polygon
            points="12,2.2 21,10.2 12,21.8 3,10.2"
            fill="currentColor"
            opacity={filled ? 1 : 0.22}
          />
        ) : null}
        <polygon
          points="12,2.2 21,10.2 12,21.8 3,10.2"
          stroke={filled ? "none" : "currentColor"}
          strokeWidth={strokeWidth}
          strokeLinejoin="round"
        />
        <path
          d="M12 2.2L15.6 11.4L12 15.2L8.4 11.4ZM3 10.2L8.4 11.4M21 10.2L15.6 11.4M12 15.2V21.8"
          stroke={filled ? "var(--bg-base)" : "currentColor"}
          strokeWidth={Math.max(1.1, strokeWidth - 0.25)}
          strokeLinecap="round"
          strokeLinejoin="round"
          opacity={filled ? 0.42 : 0.88}
        />
      </svg>
    );
  }

  return (
    <svg
      className={`${className} fs-icon--custom`}
      style={{ width: size, height: size, ...style }}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
    >
      {filled || duotone ? (
        <polygon
          points="12,2.2 20.5,7.1 20.5,16.9 12,21.8 3.5,16.9 3.5,7.1"
          fill="currentColor"
          opacity={filled ? 1 : 0.22}
        />
      ) : null}
      <polygon
        points="12,2.2 20.5,7.1 20.5,16.9 12,21.8 3.5,16.9 3.5,7.1"
        stroke={filled ? "none" : "currentColor"}
        strokeWidth={strokeWidth}
        strokeLinejoin="round"
      />
      <path
        d="M12 2.2V6.4M20.5 7.1L12 6.4M3.5 7.1L12 6.4M20.5 7.1L17.2 15.3M3.5 7.1L6.8 15.3M20.5 16.9L17.2 15.3M3.5 16.9L6.8 15.3M12 21.8L17.2 15.3M12 21.8L6.8 15.3"
        stroke={filled ? "var(--bg-base)" : "currentColor"}
        strokeWidth={Math.max(1.05, strokeWidth - 0.35)}
        strokeLinecap="round"
        strokeLinejoin="round"
        opacity={filled ? 0.38 : 0.72}
      />
      <polygon
        points="12,6.4 17.2,15.3 6.8,15.3"
        stroke={filled ? "var(--bg-base)" : "currentColor"}
        strokeWidth={Math.max(1.15, strokeWidth - 0.2)}
        strokeLinejoin="round"
        opacity={filled ? 0.55 : 1}
      />
    </svg>
  );
}

export function Icon({ name, size, weight = "regular", className = "fs-icon", style }: IconProps) {
  const id = useId();

  // Emphasized weights from older callers use MingCute's filled artwork.
  const solid = weight === "fill" || weight === "bold" || weight === "duotone";
  const isGlyph = name !== "dice" && name !== "d10" && name !== "flame";

  const glyphMarkup = useMemo(
    () => (isGlyph ? { __html: renderGlyphBody(name, solid, id) } : undefined),
    [id, isGlyph, name, solid],
  );

  if (name === "dice" || name === "d10") {
    return <PolyhedronMark sides={name === "d10" ? 10 : 20} size={size ?? 20} weight={weight} className={className} style={style} />;
  }

  if (name === "flame") {
    return <FiresideFlame size={size ?? 20} weight={weight} className={className} style={style} />;
  }

  return (
    <svg
      viewBox="0 0 24 24"
      width={size ?? 20}
      height={size ?? 20}
      data-icon={name} className={`${className} fs-icon--glyph`}
      style={size === undefined ? style : { width: size, height: size, ...style }}
      aria-hidden="true"
      focusable="false"
      dangerouslySetInnerHTML={glyphMarkup}
    />
  );
}
