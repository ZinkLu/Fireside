import type { JsonObject, JsonValue } from "@fireside/domain";
import { useSyncExternalStore } from "react";

export type StoryFontStyle = "serif" | "sans";

export type ReadingFontSize = "sm" | "md" | "lg";

export interface ReadingPrefs {
  storyFont: StoryFontStyle;
  readSize: ReadingFontSize;
}

const STORAGE_KEY = "fireside:reading-prefs";

export const DEFAULT_READING_PREFS: ReadingPrefs = {
  storyFont: "serif",
  readSize: "md",
};

function isJsonObjectValue(value: JsonValue): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isStoryFontStyle(value: JsonValue): value is StoryFontStyle {
  return value === "serif" || value === "sans";
}

function isReadingFontSize(value: JsonValue): value is ReadingFontSize {
  return value === "sm" || value === "md" || value === "lg";
}

export function parseReadingPrefs(raw: string | null): ReadingPrefs {
  if (!raw) return DEFAULT_READING_PREFS;

  try {
    // SAFETY: localStorage holds JSON written by updateReadingPrefs; fields are validated via type guards below.
    const parsed = JSON.parse(raw) as JsonValue;

    if (!isJsonObjectValue(parsed)) return DEFAULT_READING_PREFS;

    const storyFont = isStoryFontStyle(parsed.storyFont) ? parsed.storyFont : DEFAULT_READING_PREFS.storyFont;
    const readSize = isReadingFontSize(parsed.readSize) ? parsed.readSize : DEFAULT_READING_PREFS.readSize;

    return { storyFont, readSize };
  } catch {
    return DEFAULT_READING_PREFS;
  }
}

let current: ReadingPrefs = readStoredPrefs();
const listeners = new Set<() => void>();

function readStoredPrefs(): ReadingPrefs {
  if (typeof window === "undefined") return DEFAULT_READING_PREFS;

  try {
    return parseReadingPrefs(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    return DEFAULT_READING_PREFS;
  }
}

/** Apply root-level reading attributes and classes without touching @fireside/theme tokens.css. */
export function applyReadingPrefs(prefs: ReadingPrefs, target: HTMLElement | null = typeof document === "undefined" ? null : document.documentElement) {
  if (!target) return;

  target.dataset.storyFont = prefs.storyFont;
  target.dataset.readSize = prefs.readSize;

  target.classList.toggle("fs-story-font-serif", prefs.storyFont === "serif");
  target.classList.toggle("fs-story-font-sans", prefs.storyFont === "sans");
  target.classList.toggle("fs-read-size-sm", prefs.readSize === "sm");
  target.classList.toggle("fs-read-size-md", prefs.readSize === "md");
  target.classList.toggle("fs-read-size-lg", prefs.readSize === "lg");
}

export function initReadingPrefs() {
  current = readStoredPrefs();
  applyReadingPrefs(current);
}

export function updateReadingPrefs(patch: Partial<ReadingPrefs>) {
  const next: ReadingPrefs = {
    storyFont: patch.storyFont ?? current.storyFont,
    readSize: patch.readSize ?? current.readSize,
  };

  if (next.storyFont === current.storyFont && next.readSize === current.readSize) return;

  current = next;
  applyReadingPrefs(current);

  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(current));
  } catch {
    // Ignore storage quota or privacy-mode failures.
  }

  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);

  return () => { listeners.delete(listener); };
}

function getSnapshot(): ReadingPrefs {
  return current;
}

export function useReadingPrefs() {
  const prefs = useSyncExternalStore(subscribe, getSnapshot, () => DEFAULT_READING_PREFS);

  return { prefs, update: updateReadingPrefs };
}
