import { useId } from "react";

/** Inline grain texture for the cover. */
export function ProceduralTexture() {
  const filterId = `cover-grain-${useId().replace(/:/g, "")}`;

  return (
    <svg
      data-testid="procedural-texture" className="fs-procedural-texture"
      viewBox="0 0 160 160"
      preserveAspectRatio="none"
      aria-hidden="true"
      focusable="false"
    >
      <filter id={filterId} x="0%" y="0%" width="100%" height="100%">
        <feTurbulence type="fractalNoise" baseFrequency="0.82" numOctaves={2} stitchTiles="stitch" />
        <feColorMatrix type="saturate" values="0" />
      </filter>
      <rect width="160" height="160" filter={`url(#${filterId})`} />
    </svg>
  );
}
