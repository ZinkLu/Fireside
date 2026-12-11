import { persistence, storageKeys } from "../../shared/persistence.ts";
import { isJsonObject } from "@fireside/domain/json";
import {
  deriveAccentPalette,
  findModuleTheme,
  FIRESIDE_THEME,
  MODULE_THEME_PRESETS,
  type ModuleThemeSpec,
} from "@fireside/theme";
import type { JsonValue } from "@fireside/domain";
import { useSyncExternalStore } from "react";

const STORAGE_KEY = storageKeys.theme;

type StoredThemeChoice =
  | { readonly kind: "preset"; readonly id: string }
  | { readonly kind: "custom"; readonly hex: string };

const listeners = new Set<() => void>();
let cachedRaw: string | null = null;
let cachedChoice: StoredThemeChoice | null = null;


function isStringValue(value: JsonValue): value is string {
  return typeof value === "string";
}

function parseChoice(value: JsonValue): StoredThemeChoice | null {
  if (!isJsonObject(value)) return null;

  if (value.kind === "preset" && isStringValue(value.id)) return { kind: "preset", id: value.id };

  if (value.kind === "custom" && isStringValue(value.hex)) return { kind: "custom", hex: value.hex };

  return null;
}

/** Parse the stored global choice; corrupt or foreign payloads resolve to no choice. */
export function parseThemeChoice(raw: string | null): StoredThemeChoice | null {
  if (!raw) return null;

  try {
    // SAFETY: localStorage holds JSON written by writeChoice; the shape is validated via parseChoice.
    return parseChoice(JSON.parse(raw) as JsonValue);
  } catch {
    return null;
  }
}

function readChoice(): StoredThemeChoice | null {
  const raw = persistence.local.getItem(storageKeys.theme);

  if (raw !== cachedRaw) {
    cachedRaw = raw;
    cachedChoice = parseThemeChoice(raw);
  }

  return cachedChoice;
}

function writeChoice(next: StoredThemeChoice): void {
  if (typeof window === "undefined") return;

  const raw = JSON.stringify(next);

  try {
    persistence.local.setItem(STORAGE_KEY, raw);
  } catch {
    // Keep the in-memory choice even when storage is unavailable.
  }

  cachedRaw = raw;
  cachedChoice = next;

  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);

  if (typeof window === "undefined") {
    return () => { listeners.delete(listener); };
  }

  const onStorage = (event: StorageEvent) => {
    if (event.key === STORAGE_KEY) listener();
  };

  window.addEventListener("storage", onStorage);

  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

function materializeChoice(choice: StoredThemeChoice): ModuleThemeSpec {
  if (choice.kind === "preset") {
    return findModuleTheme(choice.id);
  }

  return {
    version: 1,
    id: `custom-${choice.hex.replace("#", "")}`,
    name: "自定义主色",
    tagline: `由 ${choice.hex.toUpperCase()} 自动推导的高对比暗夜色板`,
    colors: deriveAccentPalette(choice.hex),
  };
}

/** The resolved app-wide theme plus its setters. */
export interface AppThemeApi {
  theme: ModuleThemeSpec;
  presets: readonly ModuleThemeSpec[];
  setPreset: (presetId: string) => void;
  setCustomColor: (hex: string) => void;
}

/** One theme color for the whole app: lobby, cards and every table follow the same choice. */
export function useAppTheme(): AppThemeApi {
  const choice = useSyncExternalStore(subscribe, readChoice, () => null);

  return {
    theme: choice ? materializeChoice(choice) : FIRESIDE_THEME,
    presets: MODULE_THEME_PRESETS,
    setPreset: (presetId: string) => { writeChoice({ kind: "preset", id: presetId }); },
    setCustomColor: (hex: string) => { writeChoice({ kind: "custom", hex }); },
  };
}
