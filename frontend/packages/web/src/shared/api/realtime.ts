// Merge game event frames into the cache and invalidate related queries for other frames.
import { subscribeGame, subscribeWorld, type GameDraft, type GameEvent, type GameWorking, type SubscriptionState } from "@fireside/api-client";
import { isPrivateEvent, mergeEvents } from "@fireside/domain";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useRealtime } from "./connection";
import { qk } from "./qk";

export interface GameStreamHandlers {
  onEvent?: (event: GameEvent) => void;
  onDraft?: (draft: GameDraft) => void;
  onWorking?: (working: GameWorking) => void;
  onKnowledgeChanged?: (seatId: string) => void;
}

/** The "knowledge.changed" frame payload defined by the backend realtime schema. */
interface KnowledgeChangedPayload { seat_id: string }

/** Debounce state refreshes when a GM turn delivers several frames together. */
export function useGameStream(gameId: string, view: string, handlers: GameStreamHandlers = {}): SubscriptionState {
  const rt = useRealtime();
  const qc = useQueryClient();
  const [state, setState] = useState<SubscriptionState>("connecting");
  const latest = useRef(handlers);
  useEffect(() => { latest.current = handlers; });
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;

    const refreshGame = () => {
      clearTimeout(timer);
      timer = setTimeout(() => { void qc.invalidateQueries({ queryKey: qk.game(gameId) }); }, 160);
    };

    const sub = subscribeGame(rt, gameId, {}, (frame) => {
      if (frame.type === "game.event") {
        // SAFETY: the backend realtime schema sends the full GameEvent as the payload of "game.event" frames (see subscribeGame in @fireside/api-client).
        const event = frame.data.payload as GameEvent;

        if (event.kind === "note") {
          refreshGame();

          return;
        }

        const key = event.kind === "ooc" ? qk.gameOoc(gameId, view) : isPrivateEvent(event) ? qk.gamePrivate(gameId, view) : qk.gameEvents(gameId, view);
        qc.setQueryData<GameEvent[]>(key, (previous) => mergeEvents(previous ?? [], [event]));
        latest.current.onEvent?.(event);
        refreshGame();
      } else if (frame.type === "game.updated" || frame.type === "seat.changed") refreshGame();
      else if (frame.type === "knowledge.changed") {
        void qc.invalidateQueries({ queryKey: ["gameKnowledge", gameId] });
        void qc.invalidateQueries({ queryKey: ["gameRecap", gameId] });
        // SAFETY: the backend realtime schema sends a { seat_id } record as the payload of "knowledge.changed" frames.
        latest.current.onKnowledgeChanged?.((frame.data.payload as KnowledgeChangedPayload).seat_id);
      } else if (frame.type === "game.draft") {
        // SAFETY: the backend realtime schema sends the full GameDraft as the payload of "game.draft" frames.
        latest.current.onDraft?.(frame.data.payload as GameDraft);
      } else if (frame.type === "game.working") {
        // SAFETY: the backend realtime schema sends the full GameWorking as the payload of "game.working" frames.
        latest.current.onWorking?.(frame.data.payload as GameWorking);
      } else if (frame.type === "stream.resync") {
        void qc.invalidateQueries({ queryKey: qk.game(gameId) });
        void qc.invalidateQueries({ queryKey: qk.gameEvents(gameId, view) });
        void qc.invalidateQueries({ queryKey: qk.gamePrivate(gameId, view) });
        void qc.invalidateQueries({ queryKey: qk.gameOoc(gameId, view) });
        void qc.invalidateQueries({ queryKey: qk.gameRecap(gameId, view) });
        void qc.invalidateQueries({ queryKey: ["gameKnowledge", gameId] });
      }
    });

    const off = sub.onState((next, info) => {
      setState(next);

      if (next === "open") {
        // Events occurring between the first GET and subscription acknowledgement
        // must be recovered even on the first connection or a short reconnect.
        for (const key of [qk.gameEvents(gameId, view), qk.gamePrivate(gameId, view), qk.gameOoc(gameId, view)]) {
          void qc.invalidateQueries({queryKey:key, exact:true});
        }

        if (info?.gapMs) refreshGame();
      }
    });

    return () => { off(); sub.close(); clearTimeout(timer); };
  }, [rt, qc, gameId, view]);

  return state;
}

/** Refresh assets after media changes. Refetch the world if event replay fails. */
export function useWorldStream(worldId: string | undefined) {
  const rt = useRealtime();
  const qc = useQueryClient();
  useEffect(() => {
    if (!worldId) return;

    const sub = subscribeWorld(rt, worldId, {}, (frame) => {
      if (frame.type.startsWith("media.")) void qc.invalidateQueries({ queryKey: qk.media(worldId) });
      else if (frame.type === "stream.resync") void qc.invalidateQueries();
    });

    return () => { sub.close(); };
  }, [rt, qc, worldId]);
}
