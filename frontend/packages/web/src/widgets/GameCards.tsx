import type { GameSummary, ModuleCard as ApiModuleCard, Sample } from "@fireside/api-client";
import { formatWhen } from "@fireside/domain";
import { Banner, Button, Dialog, Disclosure, GameList, GameRow, Menu, ModuleCard, MotionReveal, Tag, ThemeScope, useMediaQuery } from "@fireside/ui";
import { Link } from "react-router";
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

export function RecentGamesMenu({ games, onDelete }: { games: GameSummary[]; onDelete: (game: GameSummary) => void }) {
  const wide = useMediaQuery("(min-width: 901px)");

  return (
    <nav className="lobby-recent" aria-labelledby="lobby-recent-title">
      <Disclosure label={<span id="lobby-recent-title">最近对局</span>} defaultOpen={wide}>
        <GameList className="lobby-recent__list">
          {games.map(game => (
            <GameRow
              key={game.id}
              status={game.status}
              title={game.title}
              meta={`${game.status === "ended" ? "回看" : "继续"} · ${formatWhen(game.updated_at)}`}
              renderMenuLink={body => <Link to={`/play/${encodeURIComponent(game.id)}`} title={game.title}>{body}</Link>}
              menu={<GameActionMenu game={game} onDelete={onDelete} />}
            />
          ))}
        </GameList>
      </Disclosure>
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
