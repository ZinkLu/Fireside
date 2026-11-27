import type { GamePage, GameSummary, ModuleCard as ApiModuleCard, Sample } from "@fireside/api-client";
import { formatWhen } from "@fireside/domain";
import { Banner, Button, Dialog, Disclosure, GameList, GameRow, HeroBlock, HeroCastItem, HeroCastList, HoverCard, LobbyHero, Menu, ModuleCard, MotionReveal, PanelSection, Tag, ThemeScope, useMediaQuery } from "@fireside/ui";
import { useEffect, useRef } from "react";
import { Link } from "react-router";
import { useGame, useRecentGames } from "../entities/play";
import { mergeRecentGames } from "../entities/playGames";
import { SeatAvatar } from "../features/table/CastList";
import { seatColorOf } from "../features/table/seatColor";
import { SampleAction } from "../features/installSample";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { modulePath } from "../shared/modules";
import { useModuleTheme } from "../shared/moduleTheme";

/** Overflow action menu for a game card or row. */
export function GameActionMenu({ game, onDelete }: { game: GameSummary; onDelete: (game: GameSummary) => void }) {
  return (
    <Menu
      quiet
      label={`${game.title}的操作`}
      items={[
        {
          key: "delete",
          label: "删除这一局",
          danger: true,
          onSelect: () => { onDelete(game); },
        },
      ]}
    />
  );
}

/** Confirmation dialog for deleting a game session. Mount only while open so error state resets per game. */
export function GameDeleteDialog({ game, onClose }: { game: GameSummary; onClose: () => void }) {
  const client = useClient();

  const remove = useAction((target: GameSummary) => client.DELETE(`/games/${target.id}`), {
    invalidate: [qk.playLibrary()],
    successText: "这一局已删除",
    onSuccess: onClose,
    onError: () => true,
  });

  return (
    <Dialog
      open
      onClose={() => { if (!remove.isPending) onClose(); }}
      title={`删除「${game.title}」？`}
      footer={
        <>
          <Button disabled={remove.isPending} onClick={onClose}>保留</Button>
          <Button variant="danger" loading={remove.isPending} onClick={() => { remove.mutate(game); }}>确认删除</Button>
        </>
      }
    >
      <p>这一局的记录和每个人的「我所知」都会删除，无法找回。模组不受影响。</p>
      {remove.error ? <Banner tone="danger">{errorText(remove.error)}</Banner> : null}
    </Dialog>
  );
}

/** A small, on-demand view of the same game and visible cast used by the lobby hero. */
function GamePreview({ summary }: { summary: GameSummary }) {
  const detail = useGame(summary.id);
  const game = detail.data;
  const cast = game?.seats.filter(seat => seat.scene_group && seat.role !== "gm") ?? [];
  const { theme } = useModuleTheme([summary.id, summary.module_id]);

  return (
    <ThemeScope theme={theme}>
      <LobbyHero
        compact
        live={summary.status === "active"}
        status={summary.status === "ended" ? "已结束" : "进行中"}
        meta={formatWhen(summary.updated_at)}
        title={summary.title}
        coverTitle={summary.title}
        subtitle={game?.scene_title}
        excerptSpeaker="本局进度"
        excerpt={`${String(summary.events)} 条记录 · ${summary.gm_kind === "ai" ? "AI 主持" : "真人主持"}`}
        aside={
          <HeroBlock title="在场人物" meta={game ? cast.length : undefined}>
            {detail.isPending ? <small role="status">正在读取人物…</small> : detail.isError ? <small>人物资料暂时无法读取。</small> : cast.length > 0 ? (
              <HeroCastList>
                {cast.map(seat => (
                  <HeroCastItem
                    key={seat.id}
                    name={seat.name}
                    avatar={<SeatAvatar seat={seat} color={seatColorOf(game?.seats ?? [], seat.id)} circle />}
                  />
                ))}
              </HeroCastList>
            ) : <small>这一幕还未有人物登场。</small>}
          </HeroBlock>
        }
      />
    </ThemeScope>
  );
}

export function RecentGamesMenu({ firstPage, updatedAt, currentId, onDelete }: {
  firstPage: GamePage; updatedAt: number; currentId?: string; onDelete: (game: GameSummary) => void;
}) {
  const wide = useMediaQuery("(min-width: 901px)");
  const recent = useRecentGames(firstPage, updatedAt, currentId);
  const games = mergeRecentGames(recent.data.pages);
  const loadMore = useRef<HTMLLIElement>(null);
  const { hasNextPage, isFetching, isError, fetchNextPage } = recent;

  useEffect(() => {
    if (!hasNextPage || isFetching || isError || !loadMore.current) return;

    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) void fetchNextPage();
    });

    observer.observe(loadMore.current);

    return () => { observer.disconnect(); };
  }, [hasNextPage, isFetching, isError, fetchNextPage, wide]);

  const list = (
    <GameList className={`lobby-recent__list${wide ? "" : " fs-scroll-reveal"}`}>
      {games.map(game => (
        <GameRow
          key={game.id}
          status={game.status}
          title={game.title}
          meta={`${game.status === "ended" ? "回看" : "继续"} · ${formatWhen(game.updated_at)}`}
          renderMenuLink={body => (
            <HoverCard content={() => <GamePreview summary={game} />}>
              {trigger => <Link {...trigger} to={`/play/${encodeURIComponent(game.id)}`}>{body}</Link>}
            </HoverCard>
          )}
          menu={<GameActionMenu game={game} onDelete={onDelete} />}
        />
      ))}
      {hasNextPage ? (
        <li ref={loadMore} className="lobby-recent__more">
          {isError ? <small role="alert">暂时无法读取更早的对局。</small> : null}
          <Button variant="ghost" size="sm" loading={isFetching} onClick={() => { void fetchNextPage(); }}>
            {isError ? "重试加载" : "更多对局"}
          </Button>
        </li>
      ) : null}
    </GameList>
  );

  return (
    <nav className="lobby-recent" aria-label="最近对局">
      {wide
        ? <PanelSection title="最近对局" scroll>{list}</PanelSection>
        : <Disclosure label="最近对局">{list}</Disclosure>}
    </nav>
  );
}

/** Installed adventure card shared by the game lobby home and play library. */
export function AdventureCard({ module, index = 0 }: { module: ApiModuleCard; index?: number }) {
  const version = module.latest_version;
  const startTo = version ? `/play/new/${version.id}` : undefined;
  const { theme } = useModuleTheme([module.id]);

  return (
    <MotionReveal variant="rise" delayIndex={index}>
      <ThemeScope theme={theme} className="module-card-scope">
        <ModuleCard
          kicker={version ? `第 ${String(version.number)} 版 · ${formatWhen(version.created_at)}` : "尚未发布版本"}
          badge={!version && module.missing.length > 0 ? <Tag tone="warning">还缺：{module.missing.join("、")}</Tag> : null}
          title={module.title}
          coverTitle={module.title}
          coverSeed={module.id}
          description={module.seed || undefined}
          actions={
            startTo ? (
              <>
                <Link className="fs-btn fs-btn--ghost fs-btn--sm" to={modulePath(module.id)}>查看</Link>
                <Link className="fs-btn fs-btn--sm" to={startTo}>开一局</Link>
              </>
            ) : (
              <Link className="fs-btn fs-btn--sm" to={modulePath(module.id, module.missing.length ? "" : "versions")}>去准备</Link>
            )
          }
        />
      </ThemeScope>
    </MotionReveal>
  );
}

/** Sample module card using the unified ModuleCard component. */
export function SampleCard({ sample, primary = false, index = 0 }: { sample: Sample; primary?: boolean; index?: number }) {
  const { theme } = useModuleTheme([sample.name]);

  return (
    <MotionReveal variant="rise" delayIndex={index}>
      <ThemeScope theme={theme} className="module-card-scope">
        <ModuleCard
          kicker="示例模组"
          title={sample.title}
          coverTitle={sample.title}
          coverSeed={sample.name}
          description={sample.description}
          note={sample.license_note || undefined}
          actions={<SampleAction sample={sample} primary={primary} />}
        />
      </ThemeScope>
    </MotionReveal>
  );
}
