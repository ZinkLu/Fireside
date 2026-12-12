import type { GameSummary } from "@fireside/api-client";
import { Button, EmptyState, PageHeader, SearchField, SectionHeader } from "@fireside/ui";
import { ModuleGrid } from "@fireside/play-ui";
import { useState } from "react";
import { Link } from "react-router";
import { usePlayLibrary } from "@/entities/play";
import { APP_MODULES } from "@/entities/navigation";
import { QueryState } from "@/entities/queries";
import { AdventureCard, GameActionMenu, GameDeleteDialog, RecentGamesMenu, SampleCard } from "@/widgets/gameLibrary";
import { CurrentGame } from "@/widgets/hearth";
import "@/features/modules";

export function HomePage() {
  const library = usePlayLibrary();
  const [search, setSearch] = useState("");
  const [deleting, setDeleting] = useState<GameSummary | null>(null);

  const query = search.trim().toLocaleLowerCase();

  return (
    <main className="lobby-page fs-hearth-home">
      <QueryState q={library}>
        {(data) => {
          const { current_game: current, active_game_count: activeCount } = data;
          const availableSamples = data.samples.filter((s) => !s.module_version_id);
          const adventureCount = data.modules.length + availableSamples.length;

          const shownModules = query
            ? data.modules.filter((m) => `${m.title} ${m.seed}`.toLocaleLowerCase().includes(query))
            : data.modules;

          const shownSamples = query
            ? availableSamples.filter((s) => `${s.title} ${s.description} ${s.name}`.toLocaleLowerCase().includes(query))
            : availableSamples;

          const shownCount = shownModules.length + shownSamples.length;

          return (
            <>
              <PageHeader
                title={APP_MODULES.home.label}
                meta={activeCount > 0 ? `${String(activeCount)} 局进行中` : undefined}
              />

              {data.games.items.length > 0 ? (
                <RecentGamesMenu firstPage={data.games} updatedAt={library.dataUpdatedAt} currentId={current?.id} onDelete={setDeleting} />
              ) : null}
              {current ? (
                <div data-testid="lobby-current" className="lobby-current">
                  <CurrentGame
                    summary={current}
                    module={data.modules.find((m) => m.id === current.module_id)}
                    menu={<GameActionMenu game={current} onDelete={setDeleting} />}
                  />
                </div>
              ) : null}
              <div className="lobby-content">
                <section className={current ? "home-section" : "home-section home-section--lead"} aria-label="全部冒险">
                  <SectionHeader
                    title="全部冒险"
                    meta={
                      adventureCount > 0
                        ? query
                          ? `${String(shownCount)} / ${String(adventureCount)} 部`
                          : `${String(adventureCount)} 部`
                        : undefined
                    }
                    actions={
                      adventureCount > 0 ? (
                        <SearchField
                          value={search}
                          onChange={setSearch}
                          label="搜索冒险"
                          placeholder="搜索模组标题或简介…"
                        />
                      ) : undefined
                    }
                  />
                  {shownCount > 0 ? (
                    <ModuleGrid>
                      {shownModules.map((m, i) => <AdventureCard key={m.id} module={m} index={i} />)}
                      {shownSamples.map((s, i) => <SampleCard key={s.name} sample={s} index={shownModules.length + i} />)}
                    </ModuleGrid>
                  ) : query ? (
                    <EmptyState
                      tone="quiet"
                      icon="search"
                      title="找不到相符的冒险。"
                      action={<Button onClick={() => { setSearch(""); }}>清空搜索</Button>}
                    />
                  ) : (
                    <EmptyState
                      tone="invite"
                      icon="module"
                      title="书架上还是空的。"
                      action={<Link data-variant="primary" className="fs-btn fs-btn--primary" to={APP_MODULES.modules.to}>前往工坊</Link>}
                    />
                  )}
                </section>
              </div>
            </>
          );
        }}
      </QueryState>

      {deleting ? <GameDeleteDialog key={deleting.id} game={deleting} onClose={() => { setDeleting(null); }} /> : null}
    </main>
  );
}
