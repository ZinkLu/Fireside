import type { GameDetail } from "@fireside/api-client";

/** Changes in seat or scene membership change which saved events this browser may display. */
export function gameViewKey(game?: GameDetail): string {
  if (!game) return "loading";
  const seat = game.seats.find(s => s.id === game.my_seat_id);

  return JSON.stringify([game.my_seat_id, seat?.on_scene, Boolean(game.gm)]);
}

// Query keys
export const qk = {
  allWorldDetails: () => ["world"] as const,
  allModuleDetails: () => ["module"] as const,
  allRuleDetails: () => ["rule"] as const,
  allEntities: () => ["entity"] as const,
  allDirectories: () => ["entities"] as const,
  entityDirectory: (id: string) => ["entities", id] as const,
  directory: (id: string, attributesFirst: boolean) => ["entities", id, "directory", attributesFirst] as const,
  documentSearch: (id: string, query: string) => ["entities", id, "search", query] as const,
  mediaLibrary: (id: string, filter: string, search: string) => ["media", id, "library", filter, search] as const,
  mediaReferences: (id: string) => ["mediaReferences", id] as const,
  documentAvatars: (id: string) => ["media", id, "document-avatars"] as const,
  moduleDirectory: (id: string | undefined, snapshots: string[] | undefined) => ["module-resource-directory", id, snapshots] as const,
  modulePreview: (id: string) => ["modulePreview", id] as const,
  ruleLookup: (id: string, request?: {mode: string; text: string}) => ["gameRuleLookup", id, request] as const,
  resource: (scope: {kind: string; id: string}, snapshot: string, doc: string) => ["world-resource", scope, snapshot, doc] as const,
  resources: (scope: {kind: string; id: string}, query: string) => ["world-resources", scope, query] as const,
  authoringCapabilities: () => ["authoring-capabilities"] as const,
  authoringSession: (id?: string) => id === undefined ? ["authoring-session"] as const : ["authoring-session", id] as const,
  authoringSessions: (scope: string) => ["authoring-sessions", scope] as const,
  authoringProposals: (scope: string) => ["authoring-proposals", scope] as const,
  traceList: (id: string, seat: string | undefined, limit: number) => ["agentTraces", id, seat ?? "all", limit] as const,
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
  agentTraces: (gameId: string, seatId?: string) => ["agentTraces", gameId, seatId ?? "all"] as const,
  agentTrace: (id: string) => ["agentTrace", id] as const,
  runtime: (section: "policy") => ["runtime", section] as const,
  playLibrary: () => ["playLibrary"] as const,
  recentGames: (currentId?: string) => ["playLibrary", "recent", currentId ?? "all"] as const,
  lobby: (versionId: string) => ["lobby", versionId] as const,
  game: (id: string) => ["game", id] as const,
  gameEvents: (id: string, view?: string) => view ? ["gameEvents", id, view] as const : ["gameEvents", id] as const,
  gameOoc: (id: string, view?: string) => view ? ["gameOoc", id, view] as const : ["gameOoc", id] as const,
  gamePrivate: (id: string, view?: string) => view ? ["gamePrivate", id, view] as const : ["gamePrivate", id] as const,
  gameRecap: (id: string, view?: string) => view ? ["gameRecap", id, view] as const : ["gameRecap", id] as const,
  gameBook: (id: string, view?: string) => view ? ["gameBook", id, view] as const : ["gameBook", id] as const,
  gameInvites: (id: string) => ["gameInvites", id] as const,
  invitePreview: (token: string) => ["invitePreview", token] as const,
};
