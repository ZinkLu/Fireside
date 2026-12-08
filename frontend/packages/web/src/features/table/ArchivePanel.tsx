import type { GameDetail, SeatDetail } from "@fireside/api-client";
import { seatRoleLabels } from "@fireside/domain";
import { Disclosure, EmptyState, PanelSection, Select } from "@fireside/ui";
import { useState } from "react";
import { tableImageOf } from "../../shared/api/mediaImage";
import { SeatCardView } from "./CardPanel";
import { DirectorBriefSection, GmPersonaSection, TableStates } from "./GmPanel";
import { KnowledgePanel, MarkdownText } from "./KnowledgePanel";
import { seatColorOf } from "./seatColor";

/** Dossier for observing owners and ended-game review: backstage brief, GM persona, notes, state, characters and whisper archive. */
export function ArchivePanel({ game, seats }: { game: GameDetail; seats: readonly SeatDetail[] }) {
  const others = seats.filter((seat) => seat.role !== "gm");
  const threads = game.gm?.threads ?? [];
  const [chosenThread, setChosenThread] = useState("");
  const threadSeatId = chosenThread || (threads.at(0)?.seat_id ?? others.at(0)?.seat_id ?? "");
  const activeThread = threads.find((item) => item.seat_id === threadSeatId);
  const gmNotes = game.gm?.notes.trim() ?? "";
  const stateCount = (game.gm?.game_state.length ?? 0) + (game.gm?.documents ?? []).reduce((count, doc) => count + doc.state.length, 0);

  return (
    <div className="fs-panel-stack fs-archive-panel">
      {game.gm ? (
        <>
          <DirectorBriefSection game={game} />
          {/* The owner may tune the shared GM voice while the game runs. */}
          <GmPersonaSection game={game} editable={game.status === "active"} />
        </>
      ) : null}

      {gmNotes ? (
        <PanelSection title="主持记录">
          <div className="fs-note-card"><MarkdownText text={gmNotes} /></div>
        </PanelSection>
      ) : null}

      <PanelSection title="本局状态" meta={stateCount || undefined}>
        <TableStates game={game} />
      </PanelSection>

      <PanelSection title="人物档案" meta={others.length}>
        <div className="fs-archive-seats">
          {others.map((seat) => {
            return (
              <Disclosure key={seat.seat_id} lazy label={`${seat.name} · ${seatRoleLabels[seat.role]}`}>
                <div className="fs-panel-stack fs-archive-seat-body">
                  <SeatCardView
                    seat={seat}
                    seatColor={seatColorOf(game.seats, seat.seat_id)}
                    image={tableImageOf(game.images, seat.entity_id)}
                  />
                  <PanelSection title="GM 透露">
                    <KnowledgePanel game={game} seatId={seat.seat_id} />
                  </PanelSection>
                </div>
              </Disclosure>
            );
          })}
        </div>
      </PanelSection>

      <PanelSection title="私信记录">
        {others.length > 0 ? (
          <div className="fs-whisper">
            <Select
              aria-label="查看哪位角色的私信记录"
              value={threadSeatId}
              options={others.map((seat) => ({
                value: seat.seat_id,
                label: `${seat.name}${threads.find((item) => item.seat_id === seat.seat_id)?.awaiting_gm ? " · 等回复" : ""}`,
              }))}
              onChange={setChosenThread}
            />
            {activeThread && activeThread.messages.length > 0 ? (
              <ul className="fs-whisper__list">
                {activeThread.messages.map((event) => (
                  <li
                    key={event.id}
                    className={event.kind === "reveal" ? "fs-whisper__reveal" : `fs-whisper__msg${event.author_seat_id !== threadSeatId ? " is-mine" : ""}`}
                  >
                    {event.kind === "reveal" ? (
                      <small>GM 透露{event.detail.knowledge_title ? `：${event.detail.knowledge_title}` : ""}</small>
                    ) : null}
                    <p>{event.text}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState tone="quiet" icon="mail" title="静悄悄的。" />
            )}
          </div>
        ) : (
          <EmptyState tone="quiet" icon="mail" title="静悄悄的。" />
        )}
      </PanelSection>
    </div>
  );
}
