import { getBook, getEvents, getGame, getLibrary, getLobby, getRecap, listGames, listInvites, previewInvite } from "./api";
import type { GameDetail, GameEvent, GamePage } from "@fireside/api-client";
import { mergeEvents, revealsFor } from "@fireside/domain";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { useClient } from "../../shared/api/client";
import { gameViewKey, qk } from "../../shared/api/qk";

/** Playable modules, active games and bundled adventures. */
export function usePlayLibrary() {
  const c = useClient();

  return useQuery({ queryKey: qk.playLibrary(), queryFn: ({ signal }) => getLibrary(c, signal) });
}

const FIRST_GAME_CURSOR: string | null = null;

/** Seed the first page from the lobby, then fetch older games only when requested. */
export function useRecentGames(firstPage: GamePage, updatedAt: number, currentId?: string) {
  const c = useClient();

  return useInfiniteQuery({
    queryKey: qk.recentGames(currentId),
    initialPageParam: FIRST_GAME_CURSOR,
    initialData: { pages: [firstPage], pageParams: [FIRST_GAME_CURSOR] },
    initialDataUpdatedAt: updatedAt,
    staleTime: 30_000,
    queryFn: ({ pageParam, signal }) => listGames(c, { cursor: pageParam ?? undefined, exclude_game_id: currentId }, signal),
    getNextPageParam: page => page.next_cursor ?? undefined,
  });
}

export function useLobby(versionId: string) {
  const c = useClient();

  return useQuery({ queryKey: qk.lobby(versionId), queryFn: ({ signal }) => getLobby(c, versionId, signal) });
}

export function useGame(gameId: string) {
  const c = useClient();

  return useQuery({
    queryKey: qk.game(gameId),
    queryFn: ({ signal }) => getGame(c, gameId, signal),
    refetchInterval: (query) => query.state.data?.busy ? 2000 : 15000,
  });
}

/** Merge fetched events with events already delivered in realtime. */
function useEvents(gameId: string, channel: "private" | "story" | "ooc", view: string, enabled = true) {
  const c = useClient();
  const qc = useQueryClient();
  const key = channel === "private" ? qk.gamePrivate(gameId, view) : channel === "ooc" ? qk.gameOoc(gameId, view) : qk.gameEvents(gameId, view);

  return useQuery({
    queryKey: key, enabled: enabled && view !== "loading",
    queryFn: async ({ signal }) => {
      const page = await getEvents(c, gameId, { limit: 500, channel }, signal);

      if (channel === "story") qc.setQueryData([...key, "hasEarlier"], page.has_more);

      return mergeEvents(qc.getQueryData<GameEvent[]>(key) ?? [], page.events);
    },
  });
}

export const useGameEvents = (gameId: string, view: string) => useEvents(gameId, "story", view);
export const useGamePrivate = (gameId: string, view: string) => useEvents(gameId, "private", view);
export const useGameOoc = (gameId: string, view: string) => useEvents(gameId, "ooc", view);

/** Full-history viewer-scoped recap for an ended game. */
export function useGameRecap(game: GameDetail, enabled = game.status === "ended") {
  const c = useClient();

  return useQuery({
    queryKey: qk.gameRecap(game.id, gameViewKey(game)),
    queryFn: ({ signal }) => getRecap(c, game.id, signal),
    enabled,
  });
}

/** Clues a seat holds, read from reveal events; the GM can inspect any seat's clues. */
export function useSeatReveals(game: GameDetail, seatId: string | null | undefined, enabled = true) {
  const view = gameViewKey(game);
  const active = enabled && Boolean(seatId);
  const story = useEvents(game.id, "story", view, active);
  const whispers = useEvents(game.id, "private", view, active);
  const ready = story.isSuccess && whispers.isSuccess;

  const reveals = useMemo(
    () => (seatId && story.data && whispers.data ? revealsFor([...story.data, ...whispers.data], seatId) : []),
    [seatId, story.data, whispers.data],
  );

  return { reveals, ready };
}

/** Only the GM may read the frozen module. */
export function useGameBook(game: GameDetail, enabled: boolean) {
  const c = useClient();

  return useQuery({ queryKey: qk.gameBook(game.id, gameViewKey(game)), queryFn: ({ signal }) => getBook(c, game.id, signal), enabled, staleTime: Infinity });
}

/** Active owner-only invitations for a game. */
export function useGameInvites(gameId: string, enabled = true) {
  const c = useClient();

  return useQuery({
    queryKey: qk.gameInvites(gameId),
    queryFn: ({ signal }) => listInvites(c, gameId, signal),
    enabled,
  });
}

/** Public, read-only preview of an invitation before claiming. */
export function useInvitePreview(token: string) {
  const c = useClient();

  return useQuery({
    queryKey: qk.invitePreview(token),
    queryFn: ({ signal }) => previewInvite(c, token, signal),
    enabled: token.trim().length > 0,
    staleTime: 0,
    gcTime: 0,
  });
}
