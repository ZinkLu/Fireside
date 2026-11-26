import type { GameSummary } from "@fireside/api-client";

function timestampOf(iso: string): number {
  const value = Date.parse(iso);

  return Number.isNaN(value) ? 0 : value;
}

/** Sort games by most recently updated first, preserving existing order on ties. */
export function sortRecentGames<T extends Pick<GameSummary, "updated_at">>(games: readonly T[]): T[] {
  return [...games].sort((a, b) => timestampOf(b.updated_at) - timestampOf(a.updated_at));
}

/** Feature the latest active game and keep every other game in recency order. */
export function selectLobbyGames<T extends Pick<GameSummary, "status" | "updated_at">>(games: readonly T[]) {
  const sorted = sortRecentGames(games);
  const active = sorted.filter((game) => game.status === "active");
  const current = active.at(0);

  return {
    current,
    activeCount: active.length,
    recent: sorted.filter((game) => game !== current),
  };
}
