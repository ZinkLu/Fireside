import type { GameSummary, ModuleCard } from "@fireside/api-client";
import { formatWhen, speakerOf } from "@fireside/domain";
import { HeroBlock, HeroCallout, HeroCastItem, HeroCastList, HeroChecklist, Icon, LobbyHero, MotionReveal, ThemeScope } from "@fireside/ui";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { useGame, useGameEvents } from "../entities/play";
import { SeatAvatar } from "../features/table/CastList";
import { seatColorOf } from "../features/table/seatColor";
import { gameViewKey } from "../shared/api/qk";
import { useModuleTheme } from "../shared/moduleTheme";
import { readingSpans } from "../shared/ui/readingMarkdown";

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

export function CurrentGame({ summary, module, menu }: { summary: GameSummary; module?: ModuleCard; menu?: ReactNode }) {
  const detail = useGame(summary.id);
  const events = useGameEvents(summary.id, gameViewKey(detail.data));
  const game = detail.data;
  const parts = titleParts(module?.title ?? summary.title);
  const { theme } = useModuleTheme([summary.id, summary.module_id]);
  const latest = events.data?.filter((e) => ["speech", "action", "narration"].includes(e.kind)).at(-1);
  const who = latest ? (latest.kind === "narration" ? "GM" : speakerOf(game?.seats ?? [], latest)) : undefined;
  const href = `/play/${encodeURIComponent(summary.id)}`;
  const cast = game?.seats.filter((s) => s.scene_group && s.role !== "gm") ?? [];
  const goal = nonEmpty(game?.me?.goal);
  const tasks = goal ? [] : noteTasks(game?.gm?.notes ?? "");
  const roll = game?.pending_roll;
  const timeLabel = nonEmpty(game?.scene_time) ?? formatWhen(summary.updated_at);
  const speechLine = nonEmpty(latest?.text) ?? nonEmpty(module?.seed) ?? summary.title;

  const aside = (
    <>
      <HeroBlock title="在场人物" meta={cast.length}>
        <HeroCastList>
          {cast.map((seat) => (
            <HeroCastItem
              key={seat.id}
              name={seat.name}
              avatar={
                <SeatAvatar
                  seat={seat}
                  color={seatColorOf(game?.seats ?? [], seat.id)}
                  size="md"
                  circle
                  turn={Boolean(game?.pending_speakers.includes(seat.id) && seat.id === game.my_seat_id)}
                  up={Boolean(game?.pending_speakers.includes(seat.id) && seat.id !== game.my_seat_id)}
                />
              }
            />
          ))}
        </HeroCastList>
      </HeroBlock>

      {goal ? (
        <HeroBlock title="我的目标">
          <HeroChecklist items={[{ text: goal }]} />
        </HeroBlock>
      ) : tasks.length ? (
        <HeroBlock title="主持清单" meta={`${String(tasks.filter((task) => task.done).length)}/${String(tasks.length)}`}>
          <HeroChecklist items={tasks.slice(0, 4)} />
        </HeroBlock>
      ) : null}

      <Link to={href}>
        <HeroCallout
          icon={roll ? "d10" : "book"}
          label={roll ? `待检定 · ${game.rules_name}` : "本局进度"}
          title={roll ? roll.reason : `${String(summary.events)} 条记录`}
          urgent={Boolean(roll)}
        />
      </Link>
    </>
  );

  return (
    <ThemeScope theme={theme}>
      <MotionReveal variant="dramatic" delayIndex={0}>
        <LobbyHero
          live
          status="进行中"
          meta={<><Icon name="clock" size={14} /><span>{timeLabel}</span>{menu}</>}
          eyebrow={parts.series || undefined}
          title={game?.scene_title ? titleParts(game.scene_title).name : parts.name}
          coverTitle={summary.title}
          subtitle={
            <>
              <Icon name="world" size={14} />
              <span>{summary.title}</span>
              <span aria-hidden="true">·</span>
              <span>{summary.gm_kind === "ai" ? "AI 主持" : "真人主持"}</span>
            </>
          }
          excerptSpeaker={who}
          excerpt={speechLine}
          action={
            <Link className="fs-btn fs-btn--primary fs-btn--lg" to={href}>
              继续这一局
              <Icon name="arrow" size={16} />
            </Link>
          }
          aside={aside}
        />
      </MotionReveal>
    </ThemeScope>
  );
}
