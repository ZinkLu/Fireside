import type { GameDetail } from "@fireside/api-client";

/** Changes in seat or scene membership change which saved events this browser may display. */
export function gameViewKey(game?: GameDetail): string {
  if (!game) return "loading";
  const seat = game.seats.find(s => s.id === game.my_seat_id);

  return JSON.stringify([game.my_seat_id, seat?.on_scene, Boolean(game.gm)]);
}

// Query keys
export const qk = {
  me: () => ["me"] as const,
  worlds: () => ["worlds"] as const,
  world: (id: string) => ["world", id] as const,
  entities: (worldId: string, behavior?: string) => ["entities", worldId, behavior ?? "all"] as const,
  entity: (id: string) => ["entity", id] as const,
  media: (worldId: string) => ["media", worldId] as const,
  mediaAsset: (id: string) => ["mediaAsset", id] as const,
  modules: () => ["modules"] as const,
  module: (id: string) => ["module", id] as const,
  moduleVersions: (id: string) => ["moduleVersions", id] as const,
  rules: () => ["rules"] as const,
  rule: (system: string) => ["rule", system] as const,
  agentLoops: () => ["agentLoops"] as const,
  agentTemplates: () => ["agentTemplates"] as const,
  agentTraces: (gameId: string, seatId?: string) => ["agentTraces", gameId, seatId ?? "all"] as const,
  agentTrace: (id: string) => ["agentTrace", id] as const,
  usageGlobal: (period: string) => ["usageGlobal", period] as const,
  models: () => ["models"] as const,
  settings: (section: "providers" | "model-defaults" | "model-catalog" | "preferences" | "policy") => ["settings", section] as const,
  doctor: () => ["doctor"] as const,
  playLibrary: () => ["playLibrary"] as const,
  recentGames: (currentId?: string) => ["playLibrary", "recent", currentId ?? "all"] as const,
  lobby: (versionId: string) => ["lobby", versionId] as const,
  game: (id: string) => ["game", id] as const,
  gameEvents: (id: string, view?: string) => view ? ["gameEvents", id, view] as const : ["gameEvents", id] as const,
  gameOoc: (id: string, view?: string) => view ? ["gameOoc", id, view] as const : ["gameOoc", id] as const,
  gamePrivate: (id: string, view?: string) => view ? ["gamePrivate", id, view] as const : ["gamePrivate", id] as const,
  gameRecap: (id: string, view?: string) => view ? ["gameRecap", id, view] as const : ["gameRecap", id] as const,
  gameKnowledge: (id: string, seatId?: string, view?: string) => view ? ["gameKnowledge", id, seatId ?? "mine", view] as const : ["gameKnowledge", id, seatId ?? "mine"] as const,
  gameBook: (id: string, view?: string) => view ? ["gameBook", id, view] as const : ["gameBook", id] as const,
  gameInvites: (id: string) => ["gameInvites", id] as const,
  invitePreview: (token: string) => ["invitePreview", token] as const,
};
