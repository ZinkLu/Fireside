import type { GameDetail, GameEvent, KnowledgeEntry } from "@fireside/api-client";
import { Button, EndedDockStrip, EndedRecapCard, Icon } from "@fireside/ui";
import { useMemo } from "react";
import { Link } from "react-router";
import { computeEndedSummary, formatGameTranscriptMarkdown } from "./endedSummary";
import { seatColorOf } from "./seatColor";

function downloadGameTranscript(
  game: GameDetail,
  events: readonly GameEvent[],
  knowledge?: readonly KnowledgeEntry[],
) {
  const summary = computeEndedSummary(game, events, knowledge);
  const markdown = formatGameTranscriptMarkdown(game, events, summary);
  const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${game.title.replace(/[/\\]/g, "-")}-回放记录.md`;
  link.click();
  window.setTimeout(() => { URL.revokeObjectURL(url); }, 1000);
}

/** Chronicle epilogue card rendered at the end of the story stream once a game ends. */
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

  const lastLines = useMemo(
    () => summary.lastLines.map((line) => ({
      key: line.key,
      speaker: line.speaker,
      text: line.text,
      seatColor: line.seatId ? seatColorOf(game.seats, line.seatId) : undefined,
    })),
    [game.seats, summary.lastLines],
  );

  return (
    <EndedRecapCard
      id="story-ended-recap"
      stats={{
        durationLabel: summary.durationLabel,
        sceneCount: summary.sceneCount,
        rollCount: summary.rollCount,
        critSuccessCount: summary.critSuccessCount,
        critFailCount: summary.critFailCount,
      }}
      clues={summary.clues}
      lastLines={lastLines}
      actions={(
        <>
          {!isGuest && game.module_version_id ? (
            <Link className="fs-btn fs-btn--primary fs-btn--sm" to={`/play/new/${encodeURIComponent(game.module_version_id)}`}>
              再开一局
            </Link>
          ) : null}
          <Button size="sm" onClick={() => { downloadGameTranscript(game, events, knowledge); }}>
            <Icon name="download" size={14} />
            <span>导出记录</span>
          </Button>
        </>
      )}
    />
  );
}

/** Slim action bar docked below the transcript when reviewing a finished game. */
export function EndedDockBar({
  game,
  events,
  knowledge,
  onJumpToSummary,
}: {
  game: GameDetail;
  events: readonly GameEvent[];
  knowledge?: readonly KnowledgeEntry[];
  onJumpToSummary: () => void;
}) {
  const summary = useMemo(
    () => computeEndedSummary(game, events, knowledge),
    [game, events, knowledge],
  );

  return (
    <EndedDockStrip
      sceneCount={summary.sceneCount}
      rollCount={summary.rollCount}
      onJumpToSummary={onJumpToSummary}
      actions={(
        <Button size="sm" variant="ghost" onClick={() => { downloadGameTranscript(game, events, knowledge); }}>
          <Icon name="download" size={14} />
          <span>导出记录</span>
        </Button>
      )}
    />
  );
}
