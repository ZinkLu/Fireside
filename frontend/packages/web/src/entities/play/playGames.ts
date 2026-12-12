import type { GameSummary } from "@fireside/api-client";

/** Preserve server order and avoid duplicate rows if a game changes between page reads. */
export function mergeRecentGames<T extends Pick<GameSummary, "id">>(pages: readonly { items: readonly T[] }[]): T[] {
  const seen = new Set<string>();

  return pages.flatMap(page => page.items).filter(game => {
    if (seen.has(game.id)) return false;
    seen.add(game.id);

    return true;
  });
}
