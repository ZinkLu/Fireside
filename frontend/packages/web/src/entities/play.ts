import type { EventPage, GameDetail, GameEvent, KnowledgeBook, Library, Lobby, ModuleBook } from "@fireside/api-client";
import { mergeEvents } from "@fireside/domain";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";
import { gameViewKey, qk } from "../shared/api/qk";

/** Playable modules, active games and bundled adventures. */
export function usePlayLibrary() {
  const c = useClient();

  return useQuery({ queryKey: qk.playLibrary(), queryFn: ({ signal }) => c.GET<Library>("/play/library", { signal }) });
}

export function useLobby(versionId: string) {
  const c = useClient();

  return useQuery({ queryKey: qk.lobby(versionId), queryFn: ({ signal }) => c.GET<Lobby>(`/module-versions/${versionId}/lobby`, { signal }) });
}

export function useGame(gameId: string) {
  const c = useClient();

  return useQuery({
    queryKey: qk.game(gameId),
    queryFn: ({ signal }) => c.GET<GameDetail>(`/games/${gameId}`, { signal }),
    refetchInterval: (query) => query.state.data?.busy ? 2000 : 15000,
  });
}

/** Merge fetched events with events already delivered in realtime. */
function useEvents(gameId: string, channel: "private" | "story" | "ooc", view: string) {
  const c = useClient();
  const qc = useQueryClient();
  const key = channel === "private" ? qk.gamePrivate(gameId, view) : channel === "ooc" ? qk.gameOoc(gameId, view) : qk.gameEvents(gameId, view);

  return useQuery({
    queryKey: key, enabled: view !== "loading",
    queryFn: async ({ signal }) => {
      const page = await c.GET<EventPage>(`/games/${gameId}/events`, { signal, query: { limit: 500, channel } });

      if (channel === "story") qc.setQueryData([...key, "hasEarlier"], page.has_more);

      return mergeEvents(qc.getQueryData<GameEvent[]>(key) ?? [], page.events);
    },
  });
}

export const useGameEvents = (gameId: string, view: string) => useEvents(gameId, "story", view);
export const useGamePrivate = (gameId: string, view: string) => useEvents(gameId, "private", view);
export const useGameOoc = (gameId: string, view: string) => useEvents(gameId, "ooc", view);

/** Omit seatId for the current seat. The GM can inspect other seats. */
export function useGameKnowledge(game: GameDetail, seatId?: string, enabled = true) {
  const c = useClient();

  return useQuery({ queryKey: qk.gameKnowledge(game.id, seatId, gameViewKey(game)), queryFn: ({ signal }) => c.GET<KnowledgeBook>(`/games/${game.id}/knowledge`, { signal, query: { seat_id: seatId } }), enabled });
}

/** Only the GM may read the frozen module. */
export function useGameBook(game: GameDetail, enabled: boolean) {
  const c = useClient();

  return useQuery({ queryKey: qk.gameBook(game.id, gameViewKey(game)), queryFn: ({ signal }) => c.GET<ModuleBook>(`/games/${game.id}/book`, { signal }), enabled, staleTime: Infinity });
}
