import { useGameStream } from "@/entities/play";
import { type GameDetail, type GameEvent, type GameWorking } from "@fireside/api-client";
import { useQueryClient } from "@tanstack/react-query";
import {
  type liveDraftsReducer,
} from "@/widgets/table";
import { gameViewKey, qk } from "@/shared/api/qk";

export function useTableRealtime(game: GameDetail, dispatchLive: React.Dispatch<Parameters<typeof liveDraftsReducer>[1]>, observeEvent: (event: GameEvent) => void) {
  const qc = useQueryClient();

  const connection = useGameStream(game.id, gameViewKey(game), {
    onDraft: (draft) => {
      dispatchLive({ type: "draft", draft });
    },
    onEvent: (event) => {
      dispatchLive({ type: "event", event });

      observeEvent(event);
    },
    onWorking: (working: GameWorking) => {
      qc.setQueryData<GameDetail>(qk.game(game.id), (previous) => previous && {
        ...previous,
        busy: working.busy,
        working_seat_id: working.seat_id ?? null,
        working_phase: working.phase ?? null,
        error: working.error ?? null,
      });

      dispatchLive({ type: "working", working });
    },
    onResync: () => {
      dispatchLive({ type: "reset" });
    },
  });

  return connection;
}
