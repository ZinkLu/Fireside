import type { GameSummary } from "@fireside/api-client";
import { Banner, Button, Dialog, EmptyState, GameList, Menu, ModuleGrid, PageHeader, SearchField, SectionHeader, SurfaceTray } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { usePlayLibrary } from "../entities/play";
import { ModelSetupCallout } from "../features/ModelSetupCallout";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { APP_MODULES } from "../shared/modules";
import { QueryState } from "../shared/ui/QueryState";
import { AdventureCard, GameRow, SampleCard } from "../widgets/GameCards";
import { CurrentGame, OpeningPoster } from "../widgets/HearthDesk";
import "../shared/library.css";

export function HomePage() {
  const library = usePlayLibrary();
  const client = useClient();
  const [search, setSearch] = useState("");
  const [deleting, setDeleting] = useState<GameSummary | null>(null);

  const remove = useAction((game: GameSummary) => client.DELETE(`/games/${game.id}`), {
    invalidate: [qk.playLibrary()],
    successText: "这一局已删除",
    onSuccess: () => { setDeleting(null); },
    onError: () => true,
  });

  const gameMenu = (game: GameSummary) => (
    <Menu
      label={`${game.title}的操作`}
      items={[
        {
          key: "delete",
          label: "删除这一局",
          danger: true,
          onSelect: () => { remove.reset(); setDeleting(game); },
        },
      ]}
    />
  );

  const query = search.trim().toLocaleLowerCase();

  return (
    <main className="lobby-page gap-t-home">
      <QueryState q={library}>
        {(data) => {
          const active = data.games.filter((g) => g.status === "active");
          const current = active.at(0);
          const others = current ? data.games.filter((g) => g.id !== current.id) : data.games;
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
                meta={active.length > 0 ? `${String(active.length)} 局进行中` : undefined}
              />

              {current ? (
                <CurrentGame
                  summary={current}
                  module={data.modules.find((m) => m.id === current.module_id)}
                  menu={gameMenu(current)}
                />
              ) : (
                <OpeningPoster library={data} />
              )}

              <ModelSetupCallout />

              {others.length > 0 ? (
                <section className="home-section" aria-label="其他对局">
                  <SectionHeader title="其他对局" meta={`${String(others.length)} 局`} />
                  <SurfaceTray density="compact">
                    <GameList>
                      {others.map((g, i) => <GameRow key={g.id} game={g} index={i} menu={gameMenu(g)} />)}
                    </GameList>
                  </SurfaceTray>
                </section>
              ) : null}

              <section className="home-section" aria-label="全部冒险">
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
                    hint="换个关键词试试，或清空搜索查看全部冒险。"
                    action={<Button onClick={() => { setSearch(""); }}>清空搜索</Button>}
                  />
                ) : (
                  <EmptyState
                    tone="invite"
                    icon="module"
                    title="书架上还是空的。"
                    hint="去工坊写一部模组，或导入现成的模组包，就能从这里开局。"
                    action={<Link className="fs-btn fs-btn--primary" to={APP_MODULES.modules.to}>前往工坊</Link>}
                  />
                )}
              </section>
            </>
          );
        }}
      </QueryState>

      {deleting ? (
        <Dialog
          open
          onClose={() => { if (!remove.isPending) setDeleting(null); }}
          title={`删除「${deleting.title}」？`}
          footer={
            <>
              <Button disabled={remove.isPending} onClick={() => { setDeleting(null); }}>保留</Button>
              <Button variant="danger" loading={remove.isPending} onClick={() => { remove.mutate(deleting); }}>确认删除</Button>
            </>
          }
        >
          <p>这一局的记录和每个人的「我所知」都会删除，无法找回。模组不受影响。</p>
          {remove.error ? <Banner tone="danger">{errorText(remove.error)}</Banner> : null}
        </Dialog>
      ) : null}
    </main>
  );
}
