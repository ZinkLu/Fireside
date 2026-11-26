import type { GameSummary } from "@fireside/api-client";

function timestampOf(iso: string): number {
  const value = Date.parse(iso);

  return Number.isNaN(value) ? 0 : value;
}

/** Sort games by most recently updated first, preserving existing order on ties. */
export function sortRecentGames<T extends Pick<GameSummary, "updated_at">>(games: readonly T[]): T[] {
  return [...games].sort((a, b) => timestampOf(b.updated_at) - timestampOf(a.updated_at));
}

/** Select active games sorted by most recently updated, plus the single featured active game for the lobby. */
export function selectLobbyGames<T extends Pick<GameSummary, "status" | "updated_at">>(games: readonly T[]) {
  const recent = sortRecentGames(games);
  const active = recent.filter((game) => game.status === "active");

  return {
    recent,
    active,
    current: active.at(0),
  };
}
