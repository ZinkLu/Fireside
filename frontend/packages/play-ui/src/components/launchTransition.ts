import type { CSSProperties } from "react";

export interface LaunchOrigin {
  /** Viewport X center of the launch circle origin in CSS pixels. */
  x: number;
  /** Viewport Y center of the launch circle origin in CSS pixels. */
  y: number;
  /** Diameter of the launch circle origin in CSS pixels. */
  size: number;
}

export type LaunchTransitionPhase = "expanding" | "holding" | "revealing";

/** CSS custom properties that drive the concentric-circle launch transition. */
export interface LaunchTransitionStyle extends CSSProperties {
  "--origin-x": string;
  "--origin-y": string;
  "--origin-radius": string;
  "--max-radius": string;
  "--disk-start": string;
  "--disk-end": string;
  "--launch-expand-ms": string;
  "--launch-reveal-ms": string;
}

/** Single source of truth for the concentric two-circle scene transition timings (in ms). */
export const LAUNCH_TRANSITION_TIMING = {
  expandMs: 360,
  settleMs: 100,
  revealMs: 420,
} as const;

/** Compute concentric circle geometry and synchronized CSS duration variables for a transition origin. */
export function launchTransitionVars(origin: LaunchOrigin): LaunchTransitionStyle {
  const vw = typeof window === "undefined" ? 1440 : window.innerWidth;
  const vh = typeof window === "undefined" ? 900 : window.innerHeight;
  const farX = Math.max(origin.x, vw - origin.x);
  const farY = Math.max(origin.y, vh - origin.y);
  const maxRadius = Math.ceil(Math.hypot(farX, farY)) + 24;
  const startRadius = Math.max(12, Math.round((origin.size || 30) / 2));
  const diskBase = 512;

  return {
    "--origin-x": `${String(Math.round(origin.x))}px`,
    "--origin-y": `${String(Math.round(origin.y))}px`,
    "--origin-radius": `${String(startRadius)}px`,
    "--max-radius": `${String(maxRadius)}px`,
    "--disk-start": String((startRadius * 2) / diskBase),
    "--disk-end": String((maxRadius * 2) / diskBase),
    "--launch-expand-ms": `${String(LAUNCH_TRANSITION_TIMING.expandMs)}ms`,
    "--launch-reveal-ms": `${String(LAUNCH_TRANSITION_TIMING.revealMs)}ms`,
  };
}
