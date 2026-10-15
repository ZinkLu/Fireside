// 未保存的档案草稿（13-frontend-audit FE-A01）：按「本标签页身份 · 世界 · 档案」存在 sessionStorage。
// 切换档案、手机选择器、搜索 / 类型筛选、换页签和离开页面都不会丢；刷新后也还在。sessionStorage 只属于本标签页，
// 与访客身份同样按标签页隔离；键里带身份，同一标签页换成访客身份后看不到作者的草稿。
// 只有关闭标签页会丢草稿：有草稿时离开前由浏览器确认。
import type { CharacterProfile } from "@fireside/api-client";
import { useSyncExternalStore } from "react";
import { readGuestSession } from "../../shared/api/client";

export interface WikiDraft { baseline: string; name: string; aliases: string; summary: string; profile: CharacterProfile; beliefs: string }

const STORAGE_KEY = "fireside.wiki-drafts.v1";
const listeners = new Set<() => void>();

function isDraft(value: unknown): value is WikiDraft {
  if (!value || typeof value !== "object") return false;
  const { baseline, name, aliases, summary, beliefs, profile } = value as Record<string, unknown>;
  return [baseline, name, aliases, summary, beliefs].every((field) => typeof field === "string") && typeof profile === "object" && profile !== null;
}

function load(): ReadonlyMap<string, WikiDraft> {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "{}");
    if (!value || typeof value !== "object") return new Map();
    return new Map(Object.entries(value).filter((entry): entry is [string, WikiDraft] => isDraft(entry[1])));
  } catch {
    return new Map();
  }
}

let drafts = load();
let guarded = false;

const identity = () => readGuestSession()?.principalId ?? "author";
const ownDrafts = () => [...drafts.keys()].some((key) => key.startsWith(`${identity()}:`));

/** Closing the tab is the one departure that cannot keep a draft, so the browser asks first. */
function guardUnload() {
  if (guarded) return;
  guarded = true;
  window.addEventListener("beforeunload", (event) => { if (ownDrafts()) event.preventDefault(); });
}
if (drafts.size) guardUnload();

export const wikiDraftKey = (worldId: string, entityId: string) => `${identity()}:${worldId}:${entityId}`;
export const readWikiDraft = (key: string) => drafts.get(key) ?? null;

export function writeWikiDraft(key: string, draft: WikiDraft | null) {
  const next = new Map(drafts);
  if (draft) next.set(key, draft);
  else next.delete(key);
  drafts = next;
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(Object.fromEntries(drafts)));
  } catch {
    // 存不下只失去刷新后的恢复；本标签页里切换档案照样保留
  }
  if (draft) guardUnload();
  listeners.forEach((listener) => { listener(); });
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};
export const useWikiDraft = (key: string) => useSyncExternalStore(subscribe, () => drafts.get(key) ?? null);
/** Ids of the entries in one world that hold an unsaved draft (index markers). */
export function useWikiDraftIds(worldId: string): ReadonlySet<string> {
  const all = useSyncExternalStore(subscribe, () => drafts);
  const prefix = `${identity()}:${worldId}:`;
  return new Set([...all.keys()].filter((key) => key.startsWith(prefix)).map((key) => key.slice(prefix.length)));
}
