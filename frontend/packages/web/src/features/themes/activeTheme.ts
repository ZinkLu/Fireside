import type { ThemeSpec } from "@fireside/theme";
import { useSyncExternalStore } from "react";

// The renderer has one owner at a time. An outgoing route cannot clear a newer story.
let active: { owner: symbol; spec: ThemeSpec } | null = null;
const listeners = new Set<() => void>();
const emit = () => { listeners.forEach((listener) => { listener(); }); };
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};
const snapshot = () => active?.spec ?? null;

export function activateStoryTheme(spec: ThemeSpec) {
  const owner = Symbol("story-theme");
  active = { owner, spec };
  emit();
  return () => {
    if (active?.owner !== owner) return;
    active = null;
    emit();
  };
}

export const useActiveStoryTheme = () => useSyncExternalStore(subscribe, snapshot);
