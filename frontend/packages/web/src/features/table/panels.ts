import type { GameDetail } from "@fireside/api-client";
import type { IconName } from "../../shared/ui/Icon";

/** Left wing hosts read-only reference panels; right wing hosts interactive / writable tools. */
export type LeftPanelKey = "scene" | "card" | "book" | "archive" | "recap";

export type RightPanelKey = "gm" | "messages" | "note" | "ooc";

export type PanelKey = LeftPanelKey | RightPanelKey;

export type TableRoleMode = "player" | "gm" | "spectator";

export function roleModeOf(game: GameDetail): TableRoleMode {
  if (game.me?.role === "gm") return "gm";

  if (game.my_seat_id !== null) return "player";

  return "spectator";
}

export const PANEL_ICONS: Readonly<Record<PanelKey, IconName>> = {
  scene: "bookmark",
  recap: "bookmark",
  card: "user",
  book: "module",
  archive: "archive",
  gm: "flame",
  messages: "mail",
  note: "quill",
  ooc: "users",
};

export function panelLabel(key: PanelKey, mode: TableRoleMode): string {
  switch (key) {
    case "scene":
      return "场记";
    case "recap":
      return "本局索引";
    case "card":
      return "人物";
    case "book":
      return "模组";
    case "archive":
      return "本局档案";
    case "gm":
      return "GM";
    case "messages":
      return "消息";
    case "note":
      return mode === "gm" ? "主持记录" : "自由笔记本";
    case "ooc":
      return "场外讨论";
  }
}

/** Read-only reference panels anchored in the left wing. */
export function leftPanelsFor(game: GameDetail): LeftPanelKey[] {
  const mode = roleModeOf(game);

  if (game.status === "ended") {
    if (mode === "player") return ["recap", "card"];

    return ["recap", "book", "archive"];
  }

  if (mode === "player") return ["scene", "card"];

  if (mode === "gm") return ["scene", "book"];

  return ["scene", "book", "archive"];
}

/** Interactive / writable panels anchored in the right wing. */
export function rightPanelsFor(game: GameDetail): RightPanelKey[] {
  const mode = roleModeOf(game);

  if (game.status === "ended") {
    if (mode === "spectator") return ["ooc"];

    return ["messages", "note"];
  }

  if (mode === "player") return ["messages", "note"];

  if (mode === "gm") return ["gm", "messages", "note"];

  return ["ooc"];
}

/** Spectators and ended games have little or no write surface, so the right wing opens collapsed. */
export function shouldDefaultCollapseRight(game: GameDetail): boolean {
  return game.status === "ended" || roleModeOf(game) === "spectator";
}

export function isLeftPanelKey(key: PanelKey | null): key is LeftPanelKey {
  return key === "scene" || key === "card" || key === "book" || key === "archive" || key === "recap";
}

export function isRightPanelKey(key: PanelKey | null): key is RightPanelKey {
  return key === "gm" || key === "messages" || key === "note" || key === "ooc";
}
