import type { GameDetail, GameEvent } from "@fireside/api-client";
import { Button, EmptyState, PanelSection } from "@fireside/ui";
import { ChapterList, RollIndexList } from "@fireside/play-ui";
import { useMemo } from "react";
import { useGameRecap } from "@/entities/play";
import { mapRecapToEndedSummary } from "./endedSummary";
import { extractKeyRolls, extractSceneChapters } from "./tableIndex";

/** Navigable chronicle index shown in the left wing once a game has ended. */
export function EndedIndexPanel({
  game,
  events,
  onJumpToEvent,
}: {
  game: GameDetail;
  events: readonly GameEvent[];
  onJumpToEvent: (eventId: string) => void;
}) {
  const recap = useGameRecap(game);
  const chapters = useMemo(() => extractSceneChapters(events, game.scene_title), [events, game.scene_title]);
  const rolls = useMemo(() => extractKeyRolls(events, game.seats), [events, game.seats]);
  const clues = useMemo(() => (recap.data ? mapRecapToEndedSummary(recap.data).clues : []), [recap.data]);

  const revealIds = useMemo(() => {
    const ids = new Set<string>();

    for (const event of events) {
      if (event.kind === "reveal") ids.add(event.id);
    }

    return ids;
  }, [events]);

  if (chapters.length === 0 && rolls.length === 0 && clues.length === 0) {
    return (
      <EmptyState
        tone="quiet"
        icon="bookmark"
        title="这一局未留下节点。"
      />
    );
  }

  return (
    <div className="fs-panel-stack fs-ended-index">
      {chapters.length > 0 ? (
        <PanelSection title="本局幕次" meta={chapters.length}>
          <ChapterList
            items={chapters}
            ariaLabel="本局幕次索引"
            showCurrentBadge={false}
            onSelect={(chapter) => {
              const target = chapters.find((item) => item.id === chapter.id);

              if (target) onJumpToEvent(target.eventId);
            }}
          />
        </PanelSection>
      ) : null}

      {rolls.length > 0 ? (
        <PanelSection title="关键检定" meta={rolls.length}>
          <RollIndexList
            items={rolls}
            ariaLabel="本局检定索引"
            onSelect={(roll) => {
              const target = rolls.find((item) => item.id === roll.id);

              if (target) onJumpToEvent(target.eventId);
            }}
          />
        </PanelSection>
      ) : null}

      {clues.length > 0 ? (
        <PanelSection title="揭示过的线索" meta={clues.length} tone="private">
          <ul className="fs-know" aria-label="本局线索索引">
            {clues.map((clue) => {
              const jumpable = revealIds.has(clue.key);

              return (
                <li key={clue.key} className="fs-know__item is-revealed">
                  <div className="fs-know__head">
                    <h4>{clue.title}</h4>
                    {jumpable ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="fs-index-jump"
                        onClick={() => { onJumpToEvent(clue.key); }}
                      >
                        定位
                      </Button>
                    ) : null}
                  </div>
                  {clue.text ? <p>{clue.text}</p> : null}
                </li>
              );
            })}
          </ul>
        </PanelSection>
      ) : null}
    </div>
  );
}
