import type { GameDetail, SeatDetail } from "@fireside/api-client";
import { tableImageOf } from "../../shared/api/mediaImage";
import { NotePanel, DiscussionPanel } from "./SeatPanels";
import { BookPanel } from "./BookPanel";
import { SeatCardView } from "./CardPanel";
import { GmPanel } from "./GmPanel";
import { KnowledgePanel } from "./KnowledgePanel";
import { SeatsPanel } from "./SeatsPanel";
import { GmWhispers, PlayerWhispers } from "./WhisperPanel";
import { seatColorOf } from "./seatColor";
import type { PanelKey } from "./panels";

export function PanelBody({ panel, game, me, seen }: { panel: PanelKey; game: GameDetail; me: SeatDetail | null; seen: ReadonlySet<string> }) {
  const seats = game.gm?.seats ?? [];

  switch (panel) {
    case "ooc": return <DiscussionPanel game={game} />;
    case "note": return <NotePanel game={game} seat={me ?? seats.find(s => s.role === "gm")} />;
    case "gm": return <GmPanel game={game} seats={seats} />;
    case "card": return me ? <SeatCardView gameId={game.id} seat={me} seatColor={seatColorOf(game.seats, me.seat_id)} image={tableImageOf(game.images, me.entity_id)} /> : null;
    case "knowledge": return <KnowledgePanel game={game} seen={seen} />;
    case "whispers": return game.gm ? <GmWhispers game={game} seats={seats} /> : <PlayerWhispers game={game} />;
    case "book": return <BookPanel game={game} />;
    case "seats": return <SeatsPanel game={game} />;
  }
}
