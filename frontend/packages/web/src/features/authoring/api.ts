import { createClient } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { useClient } from "../../shared/api/client";
import type { AuthoringDetail, AuthoringProposal, AuthoringSession } from "./types";

export function useAuthoringClient() {
  const client = useClient();
  return useMemo(() => createClient({ ...client.options, timeoutMs: 180_000 }), [client]);
}
export const authoringKeys = {
  sessions: (worldId: string) => ["authoring-sessions", worldId],
  session: (sessionId: string) => ["authoring-session", sessionId],
  proposals: (worldId: string) => ["authoring-proposals", worldId],
};
export function useAuthoringSessions(worldId: string, enabled = true) {
  const client = useAuthoringClient();
  return useQuery({ queryKey: authoringKeys.sessions(worldId), queryFn: () => client.GET<AuthoringSession[]>(`/worlds/${worldId}/authoring/sessions`), enabled: Boolean(worldId) && enabled });
}
export function useAuthoringSession(sessionId: string | undefined, enabled = true) {
  const client = useAuthoringClient();
  return useQuery({ queryKey: authoringKeys.session(sessionId ?? ""), queryFn: () => client.GET<AuthoringDetail>(`/authoring/sessions/${String(sessionId)}`), enabled: Boolean(sessionId) && enabled });
}
export function useAuthoringProposals(worldId: string) {
  const client = useAuthoringClient();
  return useQuery({ queryKey: authoringKeys.proposals(worldId), queryFn: () => client.GET<AuthoringProposal[]>(`/worlds/${worldId}/authoring/proposals`), enabled: Boolean(worldId) });
}
export const worldChangeKeys = (worldId: string) => [["worlds"], ["world", worldId], ["entities", worldId], ["facts", worldId], ["graph", worldId], ["eventGraph"], ["authoring-session"], authoringKeys.proposals(worldId)];
