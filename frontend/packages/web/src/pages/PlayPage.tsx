import type { GameSummary, ModuleCard } from "@fireside/api-client";
import { formatWhen } from "@fireside/domain";
import { Banner, Button, Dialog, Menu, MotionReveal, SurfaceTray, Tag, ThemeScope } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { usePlayLibrary } from "../entities/play";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { APP_MODULES, modulePath } from "../shared/modules";
import { useModuleTheme } from "../shared/moduleTheme";
import { Icon } from "../shared/ui/Icon";
import { QueryState } from "../shared/ui/QueryState";
import { GameRow, SampleCard } from "../widgets/GameCards";
import "../shared/library.css";
import "../shared/play.css";

/** Module card with a scoped accent color. */
function ModuleCardView({ module, index }: { module: ModuleCard; index: number }) {
  const version = module.latest_version;
  const startTo = version ? `/play/new/${version.id}` : undefined;
  const { theme } = useModuleTheme([module.id]);
  return <MotionReveal variant="rise" delayIndex={index}>
    <ThemeScope theme={theme} className="module-card-scope">
      <article className="fs-module">
        <div className="fs-module__body">
          <p className="fs-module__kicker" title={version?.label}>
            <Tag tone="accent">{theme.name}</Tag>
            <span>{version ? `第 ${String(version.number)} 版 · ${formatWhen(version.created_at)}` : "还没有保存版本"}</span>
          </p>
          <h3 className="fs-module__title">{module.title}</h3>
          {!version && module.missing.length > 0 ? <div className="fs-module__meta"><Tag tone="warning">还要：{module.missing.join("、")}</Tag></div> : null}
          {module.seed ? <p className="fs-module__blurb">{module.seed}</p> : null}
          <div className="fs-module__foot">
            {startTo ? <><Link className="fs-btn fs-btn--ghost fs-btn--sm" to={modulePath(module.id)}>查看</Link><Link className="fs-btn fs-btn--sm" to={startTo}>开一局</Link></> : <Link className="fs-btn fs-btn--sm" to={modulePath(module.id, module.missing.length ? "" : "versions")}>去准备</Link>}
          </div>
        </div>
      </article>
    </ThemeScope>
  </MotionReveal>;
}

export function PlayPage() {
  const library = usePlayLibrary();
  const client = useClient();
  const [deleting, setDeleting] = useState<GameSummary | null>(null);
  const remove = useAction((game: GameSummary) => client.DELETE(`/games/${game.id}`), {
    invalidate: [qk.playLibrary()], successText: "这一局已删除", onSuccess: () => { setDeleting(null); }, onError: () => true,
  });
  return <main className="study-page play-library">
    <header className="page-header study-header"><div><h1>{APP_MODULES.play.label}</h1></div></header>
    <QueryState q={library}>{({ games, modules, samples }) => { const uninstalled = samples.filter((sample) => !sample.module_version_id); return <>
      {games.length ? <section aria-label="我的局"><div className="section-heading"><h2>我的局</h2></div><SurfaceTray density="compact"><ul className="game-rows">{games.map((game, index) => <GameRow key={game.id} game={game} index={index} featured={index === 0 && game.status === "active"} menu={<Menu label={`${game.title}的操作`} items={[{ key: "delete", label: "删除这一局", danger: true, onSelect: () => { remove.reset(); setDeleting(game); } }]} />} />)}</ul></SurfaceTray></section> : null}
      <section className="home-section" aria-label="可以开局的模组"><div className="section-heading"><h2>模组</h2><Link className="text-link" to={APP_MODULES.modules.to}>去写模组<Icon name="chevron" size={13} /></Link></div>{modules.length ? <div className="module-grid">{modules.map((module, index) => <ModuleCardView key={module.id} module={module} index={index} />)}</div> : <p className="muted">还没有模组</p>}</section>
      {uninstalled.length ? <section className="home-section" aria-label="示例"><div className="section-heading"><h2>示例</h2></div><div className="module-grid">{uninstalled.map((sample, index) => <SampleCard key={sample.name} sample={sample} index={index} />)}</div></section> : null}
    </>; }}</QueryState>
    {deleting ? <Dialog open onClose={() => { if (!remove.isPending) setDeleting(null); }} title={`删除「${deleting.title}」？`} footer={<><Button disabled={remove.isPending} onClick={() => { setDeleting(null); }}>保留</Button><Button variant="danger" loading={remove.isPending} onClick={() => { remove.mutate(deleting); }}>确认删除</Button></>}><p>这一局的记录和每个人的「我所知」都会删除，无法找回。模组不受影响。</p>{remove.error ? <Banner tone="danger">{errorText(remove.error)}</Banner> : null}</Dialog> : null}
  </main>;
}
