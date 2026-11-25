import type { GameDetail } from "@fireside/api-client";
import type { IconName } from "../../shared/ui/Icon";

export type PanelKey = "gm" | "card" | "knowledge" | "whispers" | "book" | "seats" | "note" | "ooc";

/** Reference, transcript and scene pages available in a sidebar or drawer. */
export type AsideKey = PanelKey | "scene";

export const PANEL_LABELS: Readonly<Record<PanelKey, string>> = { note: "自由笔记本", ooc: "场外讨论", gm: "GM", card: "人物文档", knowledge: "我所知", whispers: "私信", book: "模组", seats: "座位" };
export const PANEL_ICONS: Readonly<Record<PanelKey, IconName>> = { note: "quill", ooc: "users", gm: "flame", card: "user", knowledge: "book", whispers: "mail", book: "module", seats: "users" };

export function panelsFor(game: GameDetail, isGuest: boolean): PanelKey[] {
  if (game.gm) return isGuest ? ["gm", "whispers", "book", "note", "ooc"] : ["gm", "whispers", "book", "note", "ooc", "seats"];

  return isGuest ? ["card", "knowledge", "note", "whispers", "ooc"] : ["card", "knowledge", "note", "whispers", "ooc", "seats"];
}

const ASIDE_EXTRA: Readonly<Record<"scene", { label: string; icon: IconName }>> = { scene: { label: "场景", icon: "bookmark" } };
export const isPanelKey = (key: AsideKey | null): key is PanelKey => key !== null && key !== "scene";
export const asideLabel = (key: AsideKey) => isPanelKey(key) ? PANEL_LABELS[key] : ASIDE_EXTRA[key].label;
export const asideIcon = (key: AsideKey): IconName => isPanelKey(key) ? PANEL_ICONS[key] : ASIDE_EXTRA[key].icon;
