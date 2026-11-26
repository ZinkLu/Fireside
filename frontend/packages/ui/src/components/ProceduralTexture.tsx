import { useId } from "react";

/** 过渡期方案，美术资源到位后替换：小范围内联 SVG 颗粒，不使用外部图片。 */
export function ProceduralTexture() {
  const filterId = `gap-t-grain-${useId().replace(/:/g, "")}`;

  return (
    <svg
      className="fs-procedural-texture"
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
