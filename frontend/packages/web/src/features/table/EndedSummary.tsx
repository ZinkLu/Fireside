import { exportTranscript } from "../../entities/play/api";
import type { GameDetail } from "@fireside/api-client";
import { Button, EndedDockStrip, EndedRecapCard, Icon } from "@fireside/ui";
import { useMemo } from "react";
import { Link } from "react-router";
import { useGameRecap } from "../../entities/play/queries";
import { useClient } from "../../shared/api/client";
import { useAction } from "../../shared/api/useAction";
import { QueryState } from "../../shared/ui/QueryState";
import { mapRecapToEndedSummary, transcriptDownloadFilename } from "./endedSummary";
import { seatColorOf } from "./seatColor";

/** Download the viewer-scoped complete Markdown transcript from the backend. */
function useDownloadGameTranscript(game: GameDetail) {
  const client = useClient();

  return useAction(
    async () => {
      const blob = await exportTranscript(client, game.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = transcriptDownloadFilename(game.title);
      link.click();
      window.setTimeout(() => { URL.revokeObjectURL(url); }, 1000);
    },
    { mutationKey: ["gameTranscript", game.id] },
  );
}

/** Chronicle epilogue card rendered at the end of the story stream once a game ends. */
export function EndedSummary({
  game,
  isGuest,
}: {
  game: GameDetail;
  isGuest: boolean;
}) {
  const recap = useGameRecap(game);
  const download = useDownloadGameTranscript(game);

  const summary = useMemo(
    () => (recap.data ? mapRecapToEndedSummary(recap.data) : null),
    [recap.data],
  );

  const lastLines = useMemo(
    () => (summary ? summary.lastLines.map((line) => ({
      key: line.key,
      speaker: line.speaker,
      text: line.text,
      seatColor: line.seatId ? seatColorOf(game.seats, line.seatId) : undefined,
    })) : []),
    [game.seats, summary],
  );

  if (!summary) {
    return (
      <section id="story-ended-recap" className="fs-ended fs-ended--recap" aria-label="本局小结">
        <QueryState q={recap} loading="正在整理本局小结…">{() => null}</QueryState>
      </section>
    );
  }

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
          <Button size="sm" loading={download.isWorking} onClick={() => { download.mutate(); }}>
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
  onJumpToSummary,
}: {
  game: GameDetail;
  onJumpToSummary: () => void;
}) {
  const recap = useGameRecap(game);
  const download = useDownloadGameTranscript(game);

  return (
    <EndedDockStrip
      sceneCount={recap.data?.scene_count ?? 0}
      rollCount={recap.data?.roll_count ?? 0}
      onJumpToSummary={onJumpToSummary}
      actions={(
        <Button size="sm" variant="ghost" loading={download.isWorking} onClick={() => { download.mutate(); }}>
          <Icon name="download" size={14} />
          <span>导出记录</span>
        </Button>
      )}
    />
  );
}
