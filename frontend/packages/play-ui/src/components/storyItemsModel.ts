/** Pure defensive formatting and run-grouping helpers for Story Table stream items. */
import { isBoolean, isNumber, isString, type JsonValue } from "@fireside/domain/json";

export type StateValue = JsonValue;

export interface FormattedStateValue {
  /** Compact visible text safe for inline chip rendering. */
  readonly text: string;
  /** Full unclipped text when the value was truncated, for tooltip inspection. */
  readonly full?: string;
}

export type StateDirection = "up" | "down" | "neutral";

export type FeedRun<T> =
  | { readonly kind: "single"; readonly item: T; readonly index: number }
  | { readonly kind: "states"; readonly items: readonly { readonly item: T; readonly index: number }[] };

const MAX_INLINE_STATE_CHARS = 72;

function safeStringify(value: JsonValue, space?: number): string {
  if (value === undefined) return "undefined";

  try {
    return JSON.stringify(value, null, space);
  } catch {
    return "—";
  }
}

/**
 * Format an open JSON state value defensively so unstable tool payloads
 * (objects, arrays, NaN, long text) never throw or break story stream layout.
 */
export function formatStateValue(value: JsonValue): FormattedStateValue | null {
  if (value === null || value === undefined) return null;

  if (isBoolean(value)) {
    return { text: value ? "是" : "否" };
  }

  if (isNumber(value)) {
    return { text: Number.isFinite(value) ? String(value) : "—" };
  }

  const raw = isString(value) ? value.trim() : safeStringify(value);

  if (!raw) return null;

  if (raw.length <= MAX_INLINE_STATE_CHARS) {
    return { text: raw };
  }

  return { text: `${raw.slice(0, MAX_INLINE_STATE_CHARS - 1)}…`, full: raw };
}

/** Compare two finite numbers to derive semantic state-change direction. */
export function stateDirectionOf(previous: JsonValue, value: JsonValue): StateDirection {
  if (!isNumber(previous) || !isNumber(value)) return "neutral";

  if (!Number.isFinite(previous) || !Number.isFinite(value)) return "neutral";

  if (value > previous) return "up";

  if (value < previous) return "down";

  return "neutral";
}

/** Safely serialize arbitrary calculation tool results for the collapsible GM log. */
export function formatCalcPayload(value: JsonValue): string {
  if (isString(value)) return value;

  return safeStringify(value, 2);
}

/** Group consecutive state-change items into compact clusters while preserving original indices. */
export function groupStateRuns<T>(items: readonly T[], isState: (item: T) => boolean): FeedRun<T>[] {
  const runs: FeedRun<T>[] = [];
  let bucket: { readonly item: T; readonly index: number }[] = [];

  const flush = () => {
    if (bucket.length === 0) return;

    runs.push({ kind: "states", items: bucket });
    bucket = [];
  };

  for (let index = 0; index < items.length; index += 1) {
    const item = items[index];

    if (isState(item)) {
      bucket.push({ item, index });
    } else {
      flush();
      runs.push({ kind: "single", item, index });
    }
  }

  flush();

  return runs;
}
