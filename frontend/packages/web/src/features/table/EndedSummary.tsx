import type { GameDetail, GameEvent, KnowledgeEntry } from "@fireside/api-client";
import { Button, Icon, Seal } from "@fireside/ui";
import { useMemo, type CSSProperties } from "react";
import { Link } from "react-router";
import { computeEndedSummary, formatGameTranscriptMarkdown } from "./endedSummary";
import { seatColorOf } from "./seatColor";
import "./ended-summary.css";

interface SeatTint extends CSSProperties {
  "--seat": string;
}

export function EndedSummary({
  game,
  events,
  knowledge,
  isGuest,
}: {
  game: GameDetail;
  events: readonly GameEvent[];
  knowledge?: readonly KnowledgeEntry[];
  isGuest: boolean;
}) {
  const summary = useMemo(
    () => computeEndedSummary(game, events, knowledge),
    [game, events, knowledge],
  );

  const exportTranscript = () => {
    const markdown = formatGameTranscriptMarkdown(game, events, summary);
    const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${game.title.replace(/[/\\]/g, "-")}-回放记录.md`;
    link.click();
    window.setTimeout(() => { URL.revokeObjectURL(url); }, 1000);
  };

  return (
    <div className="fs-turn">
      <section className="fs-ended fs-ended--recap" aria-label="本局小结">
        <span className="fs-ended__mark" aria-hidden="true">
          <Seal char="终" tone="brass" />
        </span>
        <strong>这一局结束了</strong>
        <p>记录都留着，可以慢慢回看。</p>

        <dl className="fs-ended-stats">
          <div className="fs-ended-stat">
            <dt>时长</dt>
            <dd>{summary.durationLabel}</dd>
          </div>
          <div className="fs-ended-stat">
            <dt>幕数</dt>
            <dd>{summary.sceneCount} 幕</dd>
          </div>
          <div className="fs-ended-stat">
            <dt>检定</dt>
            <dd>{summary.rollCount} 次</dd>
          </div>
          <div className="fs-ended-stat">
            <dt>大成功 / 大失败</dt>
            <dd>
              <span className="fs-ended-crit is-success">{summary.critSuccessCount}</span>
              <span className="fs-ended-crit__sep" aria-hidden="true">/</span>
              <span className="fs-ended-crit is-fail">{summary.critFailCount}</span>
            </dd>
          </div>
        </dl>

        {summary.clues.length > 0 ? (
          <div className="fs-ended-block">
            <h3>揭示过的线索</h3>
            <ul className="fs-ended-clues">
              {summary.clues.map((clue) => (
                <li key={clue.key}>
                  <strong>{clue.title}</strong>
                  {clue.text ? <span>{clue.text}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {summary.lastLines.length > 0 ? (
          <div className="fs-ended-block">
            <h3>终场余音</h3>
            <ul className="fs-ended-lines">
              {summary.lastLines.map((line) => {
                const color = line.seatId ? seatColorOf(game.seats, line.seatId) : undefined;
                const tint: SeatTint | undefined = color ? { "--seat": color } : undefined;

                return (
                  <li key={line.key} style={tint}>
                    <span className="fs-ended-lines__who">{line.speaker}</span>
                    <span className="fs-ended-lines__text">{line.text}</span>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}

        <div className="fs-ended-actions">
          {!isGuest && game.module_version_id ? (
            <Link className="fs-btn fs-btn--primary fs-btn--sm" to={`/play/new/${encodeURIComponent(game.module_version_id)}`}>
              再开一局
            </Link>
          ) : null}
          <Button size="sm" onClick={exportTranscript}>
            <Icon name="download" size={14} />
            <span>导出记录</span>
          </Button>
        </div>
      </section>
    </div>
  );
}
