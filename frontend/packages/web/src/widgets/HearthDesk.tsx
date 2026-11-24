import { gameViewKey } from "../shared/api/qk";
import type { GameSummary, Library, ModuleCard, WorldDetail } from "@fireside/api-client";
import { formatWhen, speakerOf } from "@fireside/domain";
import { MotionCard, MotionReveal, SurfaceTray, ThemeScope } from "@fireside/ui";
import type { CSSProperties } from "react";
import { Link } from "react-router";
import { useGame, useGameEvents } from "../entities/play";
import { Icon } from "../shared/ui/Icon";
import { readingSpans } from "../shared/ui/readingMarkdown";
import { APP_MODULES, modulePath } from "../shared/modules";
import { useModuleTheme } from "../shared/moduleTheme";
import { Portrait } from "../features/table/Portrait";
import { seatColorOf } from "../features/table/seatColor";

function titleParts(title: string) {
  const parts = title.split(/\s*·\s*/);
  return { series: parts.length > 1 ? parts.slice(0, -1).join(" · ") : "", name: parts[parts.length - 1] };
}

function nonEmpty(value: string | null | undefined): string | undefined {
  return value && value.trim().length > 0 ? value : undefined;
}

/** Show incomplete Markdown tasks before completed ones. */
function noteTasks(notes: string) {
  const tasks = [...notes.matchAll(/^\s*[-*+]\s+\[([ xX])\]\s+(.+)$/gm)]
    .map((match) => ({ done: match[1] !== " ", text: readingSpans(match[2]).map((span) => span.text).join("").trim() }));
  return [...tasks.filter((task) => !task.done), ...tasks.filter((task) => task.done)];
}

export function CurrentGame({ summary, module }: { summary: GameSummary; module?: ModuleCard }) {
  const detail = useGame(summary.id);
  const events = useGameEvents(summary.id, gameViewKey(detail.data));
  const game = detail.data;
  const parts = titleParts(module?.title ?? summary.title);
  const { theme } = useModuleTheme([summary.id, summary.module_id]);
  const latest = events.data?.filter(e => ["speech", "action", "narration"].includes(e.kind)).at(-1);
  const who = latest ? (latest.kind === "narration" ? "GM" : speakerOf(game?.seats ?? [], latest)) : undefined;
  const href = `/play/${encodeURIComponent(summary.id)}`;
  const cast = game?.seats.filter(s => s.scene_group && s.role !== "gm") ?? [];
  // The GM reference belongs in the private module panel.
  const goal = nonEmpty(game?.me?.goal);
  const tasks = goal ? [] : noteTasks(game?.gm?.notes ?? "");
  const roll = game?.pending_roll;
  const timeLabel = nonEmpty(game?.scene_time) ?? formatWhen(summary.updated_at);
  const speechLine = nonEmpty(latest?.text) ?? nonEmpty(module?.seed) ?? summary.title;
  return <ThemeScope theme={theme}>
    <div className="desk-spread">
      <MotionReveal variant="dramatic" delayIndex={0}>
        <article className="session-poster">
          <div className="poster-image poster-image--plain" aria-hidden="true" />
          <header>
            <span className="poster-status">进行中</span>
            <span className="poster-time"><Icon name="clock" size={14} />{timeLabel}</span>
          </header>
          <div className="poster-title">
            {parts.series ? <span>{parts.series}</span> : null}
            <h2>{game?.scene_title ? titleParts(game.scene_title).name : parts.name}</h2>
            <p><Icon name="world" size={16} />{summary.title}<i />{summary.gm_kind === "ai" ? "AI 主持" : "真人主持"}</p>
          </div>
          <footer>
            <div className="poster-speech">{who ? <strong>{who}</strong> : null}<p>{speechLine}</p></div>
            <Link className="fs-btn fs-btn--primary" to={href}>继续这一局 <Icon name="arrow" size={16} /></Link>
          </footer>
        </article>
      </MotionReveal>
      <MotionReveal variant="rise" delayIndex={1}>
        <SurfaceTray className="desk-note" aria-label="本局手记">
          <header className="desk-note-head"><h2>本局手记</h2><Icon name="book" size={18} /></header>
          <MotionCard interactive={false} className="desk-note-card">
            <h3>在场人物 <span>{cast.length}</span></h3>
            <div className="cast-strip">
              {cast.map(seat => <span className="cast-mini" key={seat.id}><span className="cast-token" style={{ "--seat": seatColorOf(game?.seats ?? [], seat.id) } as CSSProperties}><Portrait seat={seat} /></span><span>{seat.name}</span></span>)}
            </div>
          </MotionCard>
          {goal ? <MotionCard interactive={false} className="desk-note-card note-goals">
            <h3>我的目标</h3>
            <ul><li><i aria-hidden="true" /><span>{goal}</span></li></ul>
          </MotionCard> : tasks.length ? <MotionCard interactive={false} className="desk-note-card note-goals">
            <h3>主持清单 <span>{tasks.filter((task) => task.done).length}/{tasks.length}</span></h3>
            <ul>{tasks.slice(0, 5).map((task, index) => <li key={index} className={task.done ? "is-done" : undefined}>
              <i aria-hidden="true">{task.done ? <Icon name="check" size={10} /> : null}</i><span>{task.text}</span>
            </li>)}</ul>
          </MotionCard> : null}
          <Link to={href} className={`pending-link fs-motion-card is-interactive${roll ? " is-ember is-bloom" : ""}`}>
            <span className="pending-die"><Icon name={roll ? "d10" : "book"} size={20} /></span>
            <span>
              <small>{roll ? `待检定 · ${game.rules_name}` : "本局记录"}</small>
              <strong>{roll ? roll.reason : `${String(summary.events)} 条记录`}</strong>
            </span>
            <Icon name="chevron" size={15} />
          </Link>
        </SurfaceTray>
      </MotionReveal>
    </div>
  </ThemeScope>;
}

export function OpeningPoster({ library }: { library: Library }) {
  const module = library.modules.at(0);
  const sample = library.samples.at(0);
  const name = module?.title ?? sample?.title;
  const { theme } = useModuleTheme([module?.id, sample?.name]);
  if (!name) return <section className="desk-empty"><h2>还没有开过局</h2><Link className="text-link" to={APP_MODULES.modules.to}>准备模组 <Icon name="arrow" size={14} /></Link></section>;
  const parts = titleParts(name);
  const blurb = nonEmpty(module?.seed) ?? sample?.description ?? "";
  return <ThemeScope theme={theme}>
    <MotionReveal variant="dramatic">
      <div className="desk-spread no-game">
        <article className="session-poster">
          <div className="poster-image poster-image--plain" aria-hidden="true" />
          <header><span className="poster-time">{module ? "模组" : "示例模组"}</span></header>
          <div className="poster-title">{parts.series ? <span>{parts.series}</span> : null}<h2>{parts.name}</h2></div>
          <footer>
            <div className="poster-speech"><p>{blurb}</p></div>
            <Link className="fs-btn fs-btn--primary" to={module?.latest_version && !module.missing.length ? `/play/new/${module.latest_version.id}` : APP_MODULES.play.to}>开一局 <Icon name="arrow" size={16} /></Link>
          </footer>
        </article>
      </div>
    </MotionReveal>
  </ThemeScope>;
}

function DeskModuleResource({ module: m, index }: { module: ModuleCard; index: number }) {
  const edit = modulePath(m.id);
  const start = m.latest_version ? `/play/new/${m.latest_version.id}` : undefined;
  const { theme } = useModuleTheme([m.id]);
  return <MotionReveal variant="rise" delayIndex={index}>
    <ThemeScope theme={theme} style={{ height: "100%" }}>
      <article className="desk-resource fs-motion-card is-interactive">
        <div className="world-blueprint" aria-hidden="true">
          <Icon name="module" size={48} />
        </div>
        <div className="resource-copy">
          <span className="resource-type">模组{m.latest_version ? ` / V${String(m.latest_version.number)}` : " / 草稿"}</span>
          <h3><Link to={edit}>{m.title}</Link></h3>
          <p>{m.seed}</p>
          <div className="resource-links"><Link className="text-link" to={start ?? edit}>{start ? "开一局" : "继续完善"} <Icon name="arrow" size={14} /></Link></div>
        </div>
      </article>
    </ThemeScope>
  </MotionReveal>;
}

export function DeskLibrary({ worlds, modules }: { worlds: WorldDetail[]; modules: ModuleCard[] }) {
  return <section className="desk-library">
    <div className="section-heading"><h2>世界与模组</h2><Link className="text-link" to={APP_MODULES.modules.to}>全部创作 <Icon name="arrow" size={14} /></Link></div>
    <div className="resource-grid">
      {worlds.map((w, i) => <MotionReveal key={w.id} variant="rise" delayIndex={i}>
        <article className="desk-resource fs-motion-card is-interactive">
          <div className="world-blueprint" aria-hidden="true"><Icon name="world" size={54} /></div>
          <div className="resource-copy">
            <span className="resource-type">世界</span>
            <h3><Link to={`/worlds/${w.id}`}>{w.name}</Link></h3>
            <p>{w.description}</p>
            <div className="resource-links"><Link className="text-link" to={`/worlds/${w.id}`}>翻阅世界 <Icon name="arrow" size={14} /></Link></div>
          </div>
        </article>
      </MotionReveal>)}
      {modules.map((m, i) => <DeskModuleResource key={m.id} module={m} index={worlds.length + i} />)}
    </div>
  </section>;
}
