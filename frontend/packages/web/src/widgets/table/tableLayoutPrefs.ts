import { persistence, storageKeys } from "#shared/persistence";
import { isJsonObject } from "@fireside/domain/json";
import type { JsonValue } from "@fireside/domain";
import {
  clampWingWidth,
  resolveTableWidths,
  TABLE_WING_LIMITS,
  type TableWingWidths,
  type WingSide,
} from "@fireside/play-ui/table-wings";

export { clampWingWidth, resolveTableWidths, TABLE_WING_LIMITS, type TableWingWidths, type WingSide };

export interface TableLayoutPrefs extends TableWingWidths {
  cardView?: "module" | "native";
  leftCollapsed?: boolean;
  rightCollapsed?: boolean;
}

export const DEFAULT_TABLE_LAYOUT_PREFS: TableLayoutPrefs = {
  leftWidth: TABLE_WING_LIMITS.left.default,
  rightWidth: TABLE_WING_LIMITS.right.default,
};

function isFiniteNumber(value: JsonValue | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function isBoolean(value: JsonValue | undefined): value is boolean {
  return typeof value === "boolean";
}

export function tableLayoutStorageKey(gameId: string): string {
  return storageKeys.layout(gameId);
}

export function parseTableLayoutPrefs(raw: string | null): TableLayoutPrefs {
  if (!raw) return DEFAULT_TABLE_LAYOUT_PREFS;

  try {
    const parsed: unknown = JSON.parse(raw);

    if (!isJsonObject(parsed)) return DEFAULT_TABLE_LAYOUT_PREFS;

    const leftWidth = isFiniteNumber(parsed.leftWidth)
      ? clampWingWidth("left", parsed.leftWidth)
      : TABLE_WING_LIMITS.left.default;

    const rightWidth = isFiniteNumber(parsed.rightWidth)
      ? clampWingWidth("right", parsed.rightWidth)
      : TABLE_WING_LIMITS.right.default;

    const result: TableLayoutPrefs = { leftWidth, rightWidth };

    if (parsed.cardView === "module" || parsed.cardView === "native") result.cardView = parsed.cardView;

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
    return parseTableLayoutPrefs(persistence.local.getItem(tableLayoutStorageKey(gameId)));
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

  const view = prefs.cardView ?? readTableLayoutPrefs(gameId).cardView;

  if (view) normalized.cardView = view;

  if (prefs.leftCollapsed !== undefined) normalized.leftCollapsed = prefs.leftCollapsed;

  if (prefs.rightCollapsed !== undefined) normalized.rightCollapsed = prefs.rightCollapsed;

  try {
    persistence.local.setItem(tableLayoutStorageKey(gameId), JSON.stringify(normalized));
  } catch {
    // Ignore storage quota or privacy-mode failures.
  }
}
