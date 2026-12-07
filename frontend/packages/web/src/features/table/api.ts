import type { EventPage, GameDetail, GameEvent, ReadingProgress } from "@fireside/api-client";
import { mergeEvents } from "@fireside/domain";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";

/** Refresh from the returned table after a successful action. Callers display errors in place. */
export function useGameAction<V = void>(gameId: string, path: string, body: (vars: V) => object, options: { successText?: string; onDone?: () => void } = {}) {
  const client = useClient();
  const qc = useQueryClient();

  return useAction((vars: V) => client.POST<GameDetail | GameEvent>(`/games/${gameId}/${path}`, { body: body(vars) }), {
    successText: options.successText,
    onSuccess: (result) => {
      if ("seq" in result) {
        qc.setQueriesData<GameEvent[]>({ queryKey: qk.gameEvents(gameId) }, (current) => current ? mergeEvents(current, [result]) : current);
        void qc.invalidateQueries({ queryKey: qk.game(gameId) });
      } else qc.setQueryData(qk.game(gameId), result);
      options.onDone?.();
    },
    onError: () => true,
  });
}

/** Commit one viewer's durable reading position without sharing it with other seats or principals. */
export function useReadingCursorCommit(gameId: string) {
  const client = useClient();
  const qc = useQueryClient();

  return useAction(
    (lastReadSeq: number) => client.PUT<ReadingProgress>(`/games/${gameId}/reading-cursor`, {
      body: { last_read_seq: lastReadSeq },
    }),
    {
      scope: { id: `reading-cursor:${gameId}` },
      onSuccess: (progress) => {
        qc.setQueryData<GameDetail>(qk.game(gameId), (current) => {
          if (!current) return current;
          const isNewest = progress.last_read_seq >= current.last_read_seq;

          return {
            ...current,
            last_read_seq: Math.max(current.last_read_seq, progress.last_read_seq),
            unread_count: isNewest ? progress.unread_count : current.unread_count,
          };
        });
      },
      onError: () => true,
    },
  );
}

/** Load the latest event page first and fetch older events on demand. */
export function useEarlierEvents(gameId: string, view: string, firstSeq: number) {
  const client = useClient();
  const qc = useQueryClient();
  const [exhausted, setExhausted] = useState(false);

  const load = useAction(() => client.GET<EventPage>(`/games/${gameId}/events`, { query: { channel: "story", limit: 500, before_seq: firstSeq } }), {
    onSuccess: (page) => {
      qc.setQueryData<GameEvent[]>(qk.gameEvents(gameId, view), (current) => mergeEvents(current ?? [], page.events));

      if (!page.has_more) setExhausted(true);
    },
  });

  return { available: Boolean(qc.getQueryData<boolean>([...qk.gameEvents(gameId, view), "hasEarlier"])) && firstSeq > 1 && !exhausted, load };
}
