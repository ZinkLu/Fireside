/** Shared Story Table wing width limits, responsive breakpoints, and budget clamping. */

export type WingSide = "left" | "right";

export interface TableWingWidths {
  leftWidth: number;
  rightWidth: number;
}

export const TABLE_WING_LIMITS = {
  left: { default: 320, min: 220, max: 460 },
  right: { default: 332, min: 260, max: 540 },
  minMain: 460,
} as const;

export const TABLE_BREAKPOINTS = {
  /** Collapse the right interactive wing into a drawer below 1100px. */
  compact: "(max-width: 1100px)",
  /** Collapse the left reference wing into the drawer below 900px. */
  narrow: "(max-width: 900px)",
  /** Switch to the mobile Story Table layout below 720px. */
  phone: "(max-width: 720px)",
} as const;

/** Clamp one wing width within its hard bounds and optional container budget. */
export function clampWingWidth(
  side: WingSide,
  width: number,
  containerWidth?: number,
  otherVisibleWidth = 0,
): number {
  const { min, max } = TABLE_WING_LIMITS[side];
  let effectiveMax: number = max;

  if (containerWidth !== undefined && containerWidth > 0) {
    const budget = Math.floor(containerWidth - otherVisibleWidth - TABLE_WING_LIMITS.minMain);
    effectiveMax = Math.min(max, Math.max(min, budget));
  }

  return Math.round(Math.min(effectiveMax, Math.max(min, width)));
}

/** Keep both rendered wings within the available container width without altering saved preferences. */
export function resolveTableWidths(
  prefs: TableWingWidths,
  options: { containerWidth: number; leftVisible: boolean; rightVisible: boolean },
): TableWingWidths {
  const baseLeft = clampWingWidth("left", prefs.leftWidth);
  const baseRight = clampWingWidth("right", prefs.rightWidth);
  const { containerWidth, leftVisible, rightVisible } = options;

  if (containerWidth <= 0) return { leftWidth: baseLeft, rightWidth: baseRight };

  const available = Math.floor(containerWidth - TABLE_WING_LIMITS.minMain);

  if (leftVisible && rightVisible) {
    if (baseLeft + baseRight <= available) return { leftWidth: baseLeft, rightWidth: baseRight };

    const minLeft = TABLE_WING_LIMITS.left.min;
    const minRight = TABLE_WING_LIMITS.right.min;
    const spare = Math.max(0, available - (minLeft + minRight));
    const leftExtra = baseLeft - minLeft;
    const rightExtra = baseRight - minRight;
    const totalExtra = leftExtra + rightExtra;

    if (totalExtra <= 0 || spare <= 0) return { leftWidth: minLeft, rightWidth: minRight };

    const leftWidth = Math.round(minLeft + (spare * leftExtra) / totalExtra);
    const rightWidth = Math.max(minRight, Math.min(baseRight, available - leftWidth));

    return { leftWidth, rightWidth };
  }

  if (leftVisible) {
    return {
      leftWidth: clampWingWidth("left", baseLeft, containerWidth, 0),
      rightWidth: baseRight,
    };
  }

  if (rightVisible) {
    return {
      leftWidth: baseLeft,
      rightWidth: clampWingWidth("right", baseRight, containerWidth, 0),
    };
  }

  return { leftWidth: baseLeft, rightWidth: baseRight };
}
