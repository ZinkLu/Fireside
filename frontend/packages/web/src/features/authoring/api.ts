import { createClient } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import type { AuthoringDetail, AuthoringProposal, AuthoringSession } from "./types";
import { type ConversationTarget, scopeKey, targetBasePath } from "./conversationState";

export function useAuthoringClient() {
  const client = useClient();

  return useMemo(() => createClient({ ...client.options, timeoutMs: 180_000 }), [client]);
}

export const authoringKeys = {
  sessions: (scope: string) => ["authoring-sessions", scope],
  session: (sessionId: string) => ["authoring-session", sessionId],
  proposals: (scope: string) => ["authoring-proposals", scope],
};

export function useAuthoringSessions(target: ConversationTarget, enabled = true) {
  const client = useAuthoringClient();

  return useQuery({ queryKey: authoringKeys.sessions(scopeKey(target)), queryFn: () => client.GET<AuthoringSession[]>(`${targetBasePath(target)}/authoring/sessions`), enabled: (Boolean(target.worldId) || Boolean(target.moduleId)) && enabled });
}

export function useAuthoringSession(sessionId: string | undefined, enabled = true) {
  const client = useAuthoringClient();

  return useQuery({ queryKey: authoringKeys.session(sessionId ?? ""), queryFn: () => client.GET<AuthoringDetail>(`/authoring/sessions/${String(sessionId)}`), enabled: Boolean(sessionId) && enabled });
}

export function useAuthoringProposals(target: ConversationTarget) {
  const client = useAuthoringClient();

  return useQuery({ queryKey: authoringKeys.proposals(scopeKey(target)), queryFn: () => client.GET<AuthoringProposal[]>(`${targetBasePath(target)}/authoring/proposals`), enabled: Boolean(target.worldId) || Boolean(target.moduleId) });
}

/** Refresh dependent queries after the assistant changes the document collection. */
export const targetChangeKeys = (target: ConversationTarget) => [
  ...(target.moduleId ? [qk.module(target.moduleId), qk.modules()] : [qk.world(target.worldId), qk.worlds()]),
  ["entities"], ["entity"], ["authoring-session"], authoringKeys.sessions(scopeKey(target)), authoringKeys.proposals(scopeKey(target)),
];
