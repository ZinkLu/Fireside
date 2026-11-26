import type { GameSummary, ModuleCard as ApiModuleCard, Sample } from "@fireside/api-client";
import { formatWhen } from "@fireside/domain";
import { GameRow as UiGameRow, ModuleCard, MotionReveal, Tag, ThemeScope } from "@fireside/ui";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { SampleAction } from "../features/installSample";
import { modulePath } from "../shared/modules";
import { useModuleTheme } from "../shared/moduleTheme";

/** Game library list row powered by @fireside/ui GameRow. */
export function GameRow({ game, featured = false, menu, index = 0 }: { game: GameSummary; featured?: boolean; menu?: ReactNode; index?: number }) {
  const ended = game.status === "ended";

  return (
    <UiGameRow
      index={index}
      status={ended ? "ended" : "active"}
      title={<Link to={`/play/${game.id}`}>{game.title}</Link>}
      meta={
        <>
          {ended ? "已结束 · " : ""}
          {game.seats} 个座位 · {game.gm_kind === "ai" ? "AI 主持" : "真人主持"} · <span className="fs-num">{game.events}</span> 条记录 · {formatWhen(game.updated_at)}
        </>
      }
      action={
        <Link className={`fs-btn fs-btn--sm${featured ? " fs-btn--primary" : ""}`} to={`/play/${game.id}`}>
          {ended ? "回看" : featured ? "继续这一局" : "继续"}
        </Link>
      }
      menu={menu}
    />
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
