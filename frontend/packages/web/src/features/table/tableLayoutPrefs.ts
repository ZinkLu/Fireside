import type { JsonObject, JsonValue } from "@fireside/domain";
import {
  clampWingWidth,
  resolveTableWidths,
  TABLE_WING_LIMITS,
  type TableWingWidths,
  type WingSide,
} from "@fireside/ui/table-wings";

export { clampWingWidth, resolveTableWidths, TABLE_WING_LIMITS, type TableWingWidths, type WingSide };

export interface TableLayoutPrefs extends TableWingWidths {
  leftCollapsed?: boolean;
  rightCollapsed?: boolean;
}

export const DEFAULT_TABLE_LAYOUT_PREFS: TableLayoutPrefs = {
  leftWidth: TABLE_WING_LIMITS.left.default,
  rightWidth: TABLE_WING_LIMITS.right.default,
};

const STORAGE_PREFIX = "fireside:table-layout:";

function isJsonObjectValue(value: JsonValue): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFiniteNumber(value: JsonValue | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isBoolean(value: JsonValue | undefined): value is boolean {
  return typeof value === "boolean";
}

export function tableLayoutStorageKey(gameId: string): string {
  return `${STORAGE_PREFIX}${gameId}`;
}

export function parseTableLayoutPrefs(raw: string | null): TableLayoutPrefs {
  if (!raw) return DEFAULT_TABLE_LAYOUT_PREFS;

  try {
    // SAFETY: localStorage holds JSON written by writeTableLayoutPrefs; every field is validated via type guards below.
    const parsed = JSON.parse(raw) as JsonValue;

    if (!isJsonObjectValue(parsed)) return DEFAULT_TABLE_LAYOUT_PREFS;

    const leftWidth = isFiniteNumber(parsed.leftWidth)
      ? clampWingWidth("left", parsed.leftWidth)
      : TABLE_WING_LIMITS.left.default;

    const rightWidth = isFiniteNumber(parsed.rightWidth)
      ? clampWingWidth("right", parsed.rightWidth)
      : TABLE_WING_LIMITS.right.default;

    const result: TableLayoutPrefs = { leftWidth, rightWidth };

    if (isBoolean(parsed.leftCollapsed)) result.leftCollapsed = parsed.leftCollapsed;

    if (isBoolean(parsed.rightCollapsed)) result.rightCollapsed = parsed.rightCollapsed;

    return result;
  } catch {
    return DEFAULT_TABLE_LAYOUT_PREFS;
  }
}

export function readTableLayoutPrefs(gameId: string): TableLayoutPrefs {
  if (typeof window === "undefined" || !gameId) return DEFAULT_TABLE_LAYOUT_PREFS;

  try {
    return parseTableLayoutPrefs(window.localStorage.getItem(tableLayoutStorageKey(gameId)));
  } catch {
    return DEFAULT_TABLE_LAYOUT_PREFS;
  }
}

export function writeTableLayoutPrefs(gameId: string, prefs: TableLayoutPrefs): void {
  if (typeof window === "undefined" || !gameId) return;

  const normalized: TableLayoutPrefs = {
    leftWidth: clampWingWidth("left", prefs.leftWidth),
    rightWidth: clampWingWidth("right", prefs.rightWidth),
  };

  if (prefs.leftCollapsed !== undefined) normalized.leftCollapsed = prefs.leftCollapsed;

  if (prefs.rightCollapsed !== undefined) normalized.rightCollapsed = prefs.rightCollapsed;

  try {
    window.localStorage.setItem(tableLayoutStorageKey(gameId), JSON.stringify(normalized));
  } catch {
    // Ignore storage quota or privacy-mode failures.
  }
}
