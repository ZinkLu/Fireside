import {
  deriveAccentPalette,
  findModuleTheme,
  FIRESIDE_THEME,
  MODULE_THEME_PRESETS,
  type ModuleThemeSpec,
} from "@fireside/theme";
import { useSyncExternalStore } from "react";

const STORAGE_KEY = "fireside.module-themes.v1";

type StoredThemeChoice =
  | { readonly kind: "preset"; readonly id: string }
  | { readonly kind: "custom"; readonly hex: string };

type ThemeStoreMap = Partial<Record<string, StoredThemeChoice>>;

const listeners = new Set<() => void>();
const EMPTY_STORE: ThemeStoreMap = {};
let cachedRaw: string | null = null;
let cachedMap = EMPTY_STORE;

/** A plain JSON record; theme choices are only ever stored keyed by module or world id. */
function isStoredRecord(value: unknown): value is ThemeStoreMap {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function readStore(): ThemeStoreMap {
  if (typeof window === "undefined") return {};

  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);

    if (raw === cachedRaw) return cachedMap;
    cachedRaw = raw;

    if (!raw) {
      cachedMap = {};

      return cachedMap;
    }

    const parsed: unknown = JSON.parse(raw);

    if (isStoredRecord(parsed)) {
      cachedMap = parsed;

      return cachedMap;
    }
  } catch {
    // Ignore corrupt localStorage entries.
  }

  cachedMap = {};

  return cachedMap;
}

function writeStore(next: ThemeStoreMap): void {
  if (typeof window === "undefined") return;

  try {
    const raw = JSON.stringify(next);
    window.localStorage.setItem(STORAGE_KEY, raw);
    cachedRaw = raw;
    cachedMap = next;
  } catch {
    cachedMap = next;
  }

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

export function setModuleThemePreset(keys: readonly (string | null | undefined)[], presetId: string): void {
  const next = { ...readStore() };
  const choice: StoredThemeChoice = { kind: "preset", id: presetId };

  for (const key of keys) {
    if (key) next[key] = choice;
  }

  writeStore(next);
}

export function setModuleThemeCustomColor(keys: readonly (string | null | undefined)[], hex: string): void {
  const next = { ...readStore() };
  const choice: StoredThemeChoice = { kind: "custom", hex };

  for (const key of keys) {
    if (key) next[key] = choice;
  }

  writeStore(next);
}

/** The resolved module theme plus the setters bound to this component's keys. */
export interface ModuleThemeApi {
  theme: ModuleThemeSpec;
  presets: readonly ModuleThemeSpec[];
  setPreset: (presetId: string) => void;
  setCustomColor: (hex: string) => void;
}

export function useModuleTheme(
  keys: readonly (string | null | undefined)[],
): ModuleThemeApi {
  const store = useSyncExternalStore(subscribe, readStore, () => EMPTY_STORE);
  let theme: ModuleThemeSpec | null = null;

  for (const key of keys) {
    if (!key) continue;
    const found = store[key];

    if (found) {
      theme = materializeChoice(found);
      break;
    }
  }

  return {
    theme: theme ?? FIRESIDE_THEME,
    presets: MODULE_THEME_PRESETS,
    setPreset: (presetId: string) => { setModuleThemePreset(keys, presetId); },
    setCustomColor: (hex: string) => { setModuleThemeCustomColor(keys, hex); },
  };
}
