import type { GameDetail, GameEvent, KnowledgeEntry, SeatDetail } from "@fireside/api-client";
import { tableImageOf } from "../../shared/api/mediaImage";
import { ArchivePanel } from "./ArchivePanel";
import { BookPanel } from "./BookPanel";
import { SeatCardView } from "./CardPanel";
import { EndedIndexPanel } from "./EndedIndexPanel";
import { GmPanel } from "./GmPanel";
import { MessagesPanel, type MessageSubTab } from "./MessagesPanel";
import type { PanelKey } from "./panels";
import { DiscussionPanel, NotePanel } from "./SeatPanels";
import { seatColorOf } from "./seatColor";

export function PanelBody({
  panel,
  game,
  me,
  seen,
  events,
  knowledge,
  messageTab,
  onChangeMessageTab,
  unreadWhisper,
  onJumpToEvent,
}: {
  panel: Exclude<PanelKey, "scene">;
  game: GameDetail;
  me: SeatDetail | null;
  seen: ReadonlySet<string>;
  events: readonly GameEvent[];
  knowledge?: readonly KnowledgeEntry[];
  messageTab: MessageSubTab;
  onChangeMessageTab: (next: MessageSubTab) => void;
  unreadWhisper?: boolean;
  onJumpToEvent: (eventId: string) => void;
}) {
  const seats = game.gm?.seats ?? [];

  switch (panel) {
    case "recap":
      return <EndedIndexPanel game={game} events={events} knowledge={knowledge} onJumpToEvent={onJumpToEvent} />;
    case "archive":
      return <ArchivePanel game={game} seats={seats} />;
    case "messages":
      return (
        <MessagesPanel
          game={game}
          seats={seats}
          activeTab={messageTab}
          onChangeTab={onChangeMessageTab}
          unreadWhisper={unreadWhisper}
        />
      );
    case "ooc":
      return <DiscussionPanel game={game} />;
    case "note":
      return (
        <NotePanel
          game={game}
          seat={me ?? seats.find((s) => s.role === "gm")}
          seen={seen}
          showReveals={me !== null && me.role !== "gm"}
        />
      );
    case "gm":
      return <GmPanel game={game} seats={seats} />;
    case "card":
      return me ? (
        <SeatCardView
          seat={me}
          seatColor={seatColorOf(game.seats, me.seat_id)}
          image={tableImageOf(game.images, me.entity_id)}
        />
      ) : null;
    case "book":
      return <BookPanel game={game} />;
  }
}
