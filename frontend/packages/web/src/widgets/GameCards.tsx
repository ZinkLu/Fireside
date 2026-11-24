import type { GameSummary, Sample } from "@fireside/api-client";
import { formatWhen } from "@fireside/domain";
import { MotionReveal, Tag, ThemeScope } from "@fireside/ui";
import type { CSSProperties, ReactNode } from "react";
import { Link } from "react-router";
import { SampleAction } from "../features/installSample";
import { useModuleTheme } from "../shared/moduleTheme";

/** Game library list */
export function GameRow({ game, featured = false, menu, index = 0 }: { game: GameSummary; featured?: boolean; menu?: ReactNode; index?: number }) {
  const ended = game.status === "ended";
  return <li className={`game-row fs-motion-card is-interactive fs-motion-rise${ended ? " is-ended" : ""}`} style={{ "--fs-stagger-i": Math.max(0, Math.min(8, index)) } as CSSProperties}>
    <Link to={`/play/${game.id}`} className="game-row-main">
      <strong>{game.title}</strong>
      <small>{ended ? "已结束 · " : ""}{game.seats} 个座位 · {game.gm_kind === "ai" ? "AI 当 GM" : "人当 GM"} · <span className="fs-num">{game.events}</span> 条记录 · {formatWhen(game.updated_at)}</small>
    </Link>
    <Link className={`fs-btn fs-btn--sm${featured ? " fs-btn--primary" : ""}`} to={`/play/${game.id}`}>{ended ? "回看" : featured ? "继续这一局" : "继续"}</Link>
    {menu}
  </li>;
}

/** Sample module card */
export function SampleCard({ sample, primary = false, index = 0 }: { sample: Sample; primary?: boolean; index?: number }) {
  const { theme } = useModuleTheme([sample.name]);
  return <MotionReveal variant="rise" delayIndex={index}><ThemeScope theme={theme} className="module-card-scope"><article className="fs-module">
    <div className="fs-module__body">
      <p className="fs-module__kicker"><Tag tone="accent">{theme.name}</Tag><span>示例模组</span></p>
      <h3 className="fs-module__title">{sample.title}</h3>
      <p className="fs-module__blurb">{sample.description}</p>
      {sample.license_note ? <p className="module-card-note" title={sample.license_note}>{sample.license_note}</p> : null}
      <div className="fs-module__foot"><SampleAction sample={sample} primary={primary} /></div>
    </div>
  </article></ThemeScope></MotionReveal>;
}
