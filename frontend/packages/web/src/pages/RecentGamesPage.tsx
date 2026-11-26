import type { GameSummary } from "@fireside/api-client";
import { EmptyState, GameList, PageHeader, SurfaceTray } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { usePlayLibrary } from "../entities/play";
import { sortRecentGames } from "../entities/playGames";
import { APP_MODULES } from "../shared/modules";
import { QueryState } from "../shared/ui/QueryState";
import { GameActionMenu, GameDeleteDialog, GameRow } from "../widgets/GameCards";
import "../shared/library.css";

export function RecentGamesPage() {
  const library = usePlayLibrary();
  const [deleting, setDeleting] = useState<GameSummary | null>(null);

  return (
    <main className="lobby-page">
      <QueryState q={library}>
        {(data) => {
          const games = sortRecentGames(data.games);

          return (
            <>
              <PageHeader
                title={APP_MODULES.games.label}
                meta={games.length > 0 ? `${String(games.length)} 局` : undefined}
              />

              {games.length > 0 ? (
                <section aria-label="最近对局列表">
                  <SurfaceTray density="compact">
                    <GameList>
                      {games.map((game, index) => (
                        <GameRow
                          key={game.id}
                          game={game}
                          index={index}
                          menu={<GameActionMenu game={game} onDelete={setDeleting} />}
                        />
                      ))}
                    </GameList>
                  </SurfaceTray>
                </section>
              ) : (
                <EmptyState
                  tone="invite"
                  icon="clock"
                  title="尚未开始对局"
                  hint="去大厅选择一部冒险即可开始。"
                  action={<Link className="fs-btn fs-btn--primary" to={APP_MODULES.home.to}>{`返回${APP_MODULES.home.label}`}</Link>}
                />
              )}
            </>
          );
        }}
      </QueryState>

      {deleting ? <GameDeleteDialog key={deleting.id} game={deleting} onClose={() => { setDeleting(null); }} /> : null}
    </main>
  );
}
