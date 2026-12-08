import { useId, useMemo, type CSSProperties } from "react";
import { DieIcon } from "./DieCanvas";
import { renderGlyphBody, type GlyphName } from "./iconGlyphs";

export type IconName = GlyphName | "workshop" | "flame" | "dice" | "d10";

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

/** FireBuddy's original Workshop quill, with an open vane in regular and a filled selected state. */
function WorkshopQuill({
  size,
  selected,
  className,
  style,
  id,
}: {
  size: number;
  selected: boolean;
  className: string;
  style?: CSSProperties;
  id: string;
}) {
  const maskId = `${id}-vanebase`;

  const sharedProps = {
    className: `${className} fs-icon--custom`,
    style: { width: size, height: size, ...style },
    viewBox: "0 0 24 24",
    fill: "none",
    strokeLinecap: "round",
    strokeLinejoin: "round",
    "aria-hidden": true,
    focusable: "false",
  } as const;

  if (selected) {
    return (
      <svg {...sharedProps}>
        <defs>
          <mask id={maskId} maskUnits="userSpaceOnUse" x="0" y="0" width="24" height="24">
            <rect width="24" height="24" fill="white" />
            <path d="M7.45 15.4Q10.7 11.55 14.1 8.55" stroke="black" strokeWidth="1.4" />
          </mask>
        </defs>
        <path d="M7.15 15.65C6.05 12.35 7.15 8.9 10.35 6.15C12.8 4.05 16.1 2.9 20.6 2.55C20.55 5 19.9 7.1 18.6 9.05L15.45 10.35L17.5 10.5C15.4 14.2 11.8 16.5 7.15 15.65Z" fill="currentColor" stroke="currentColor" strokeWidth="1.25" mask={`url(#${maskId})`} />
        <path d="M3.6 20.2Q5.25 17.8 7.45 15.4" stroke="currentColor" strokeWidth="1.8" />
        <path d="M3.6 20.2Q6.1 19.45 8 20Q9.8 20.5 12 19.95" stroke="currentColor" strokeWidth="1.65" />
      </svg>
    );
  }

  return (
    <svg {...sharedProps}>
      <path d="M7.15 15.65C6.05 12.35 7.15 8.9 10.35 6.15C12.8 4.05 16.1 2.9 20.6 2.55C20.55 5 19.9 7.1 18.6 9.05L15.45 10.35L17.5 10.5C15.4 14.2 11.8 16.5 7.15 15.65Z" stroke="currentColor" strokeWidth="1.55" />
      <path d="M3.6 20.2Q7.75 14.5 14.1 8.55" stroke="currentColor" strokeWidth="1.65" />
      <path d="M3.6 20.2Q6.1 19.45 8 20Q9.8 20.5 12 19.95" stroke="currentColor" strokeWidth="1.45" />
    </svg>
  );
}

export function Icon({ name, size, weight = "regular", className = "fs-icon", style }: IconProps) {
  const id = useId();

  // Emphasized weights from older callers use MingCute's filled artwork.
  const solid = weight === "fill" || weight === "bold" || weight === "duotone";
  const isGlyph = name !== "dice" && name !== "d10" && name !== "flame" && name !== "workshop";

  const glyphMarkup = useMemo(
    () => (isGlyph ? { __html: renderGlyphBody(name, solid, id) } : undefined),
    [id, isGlyph, name, solid],
  );

  if (name === "workshop") {
    return <WorkshopQuill size={size ?? 20} selected={solid} className={className} style={style} id={id} />;
  }

  if (name === "dice" || name === "d10") {
    return <DieIcon sides={name === "d10" ? 10 : 20} size={size} className={className} style={style} />;
  }

  if (name === "flame") {
    return <FiresideFlame size={size ?? 20} weight={weight} className={className} style={style} />;
  }

  return (
    <svg
      viewBox="0 0 24 24"
      width={size ?? 20}
      height={size ?? 20}
      className={`${className} fs-icon--glyph`}
      style={size === undefined ? style : { width: size, height: size, ...style }}
      aria-hidden="true"
      focusable="false"
      dangerouslySetInnerHTML={glyphMarkup}
    />
  );
}
