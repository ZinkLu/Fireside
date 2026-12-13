import type { GameDetail, SeatDetail } from "@fireside/api-client";
import { ChatMessagesShell, type ChatSubTab } from "@fireside/play-ui";
import { DiscussionPanel } from "./SeatPanels";
import { GmWhispers, PlayerWhispers } from "./WhisperPanel";

export type MessageSubTab = ChatSubTab;

/** Full-height IM messaging surface pairing private whispers with out-of-character table talk. */
export function MessagesPanel({
  game,
  seats,
  activeTab,
  onChangeTab,
  unreadWhisper,
}: {
  game: GameDetail;
  seats: readonly SeatDetail[];
  activeTab: MessageSubTab;
  onChangeTab: (next: MessageSubTab) => void;
  unreadWhisper?: boolean;
}) {
  return (
    <ChatMessagesShell activeTab={activeTab} onChangeTab={onChangeTab} unreadWhisper={unreadWhisper}>
      {activeTab === "whispers" ? (
        game.gm ? <GmWhispers game={game} seats={seats} /> : <PlayerWhispers game={game} />
      ) : (
        <DiscussionPanel game={game} />
      )}
    </ChatMessagesShell>
  );
}
