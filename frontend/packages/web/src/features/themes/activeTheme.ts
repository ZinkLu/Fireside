import type { ThemeSpec } from "@fireside/theme";
import { useSyncExternalStore } from "react";

export interface StoryIdentity { title: string; worldName: string; worldId: string }
export interface ActiveStory {
  owner: symbol;
  channelId: string;
  spec: ThemeSpec | null;
  identity: StoryIdentity | null;
  ready: boolean;
}
let active: ActiveStory | null = null;
let owner: symbol | null = null;
const listeners = new Set<() => void>();
const emit = () => { listeners.forEach(listener => { listener(); }); };
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};
const snapshot = () => active;

export function claimActiveStory(next: symbol) { owner = next; }
export function publishActiveStory(next: ActiveStory) {
  if (owner !== next.owner) return;
  active = next;
  emit();
}
export function releaseActiveStory(previous: symbol) {
  // Layout cleanup precedes the next route's mount. Keep the old palette through
  // that handoff, but clear it on a genuine departure from a story route.
  queueMicrotask(() => {
    if (owner !== previous || /^\/(?:channels|theatre)\/[^/]+/.test(window.location.pathname)) return;
    owner = null;
    active = null;
    emit();
  });
}
export const useActiveStory = () => useSyncExternalStore(subscribe, snapshot);
export const useActiveStoryTheme = () => useActiveStory()?.spec ?? null;
