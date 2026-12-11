import { getAuthoringSession, listModuleProposals, listModuleSessions, listWorldProposals, listWorldSessions } from "../../entities/authoring/api";
import { createClient } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { type ConversationTarget, scopeKey } from "./conversationState";

export function useAuthoringClient() {
  const client = useClient();

  return useMemo(() => createClient({ ...client.options, timeoutMs: 180_000 }), [client]);
}

export function useAuthoringSessions(target: ConversationTarget, enabled = true) {
  const client = useAuthoringClient();

  return useQuery({ queryKey: qk.authoringSessions(scopeKey(target)), queryFn: () => target.moduleId ? listModuleSessions(client, target.moduleId) : listWorldSessions(client, target.worldId), enabled: (Boolean(target.worldId) || Boolean(target.moduleId)) && enabled });
}

export function useAuthoringSession(sessionId: string | undefined, enabled = true) {
  const client = useAuthoringClient();

  return useQuery({ queryKey: qk.authoringSession(sessionId ?? ""), queryFn: () => getAuthoringSession(client, String(sessionId)), enabled: Boolean(sessionId) && enabled });
}

export function useAuthoringProposals(target: ConversationTarget) {
  const client = useAuthoringClient();

  return useQuery({ queryKey: qk.authoringProposals(scopeKey(target)), queryFn: () => target.moduleId ? listModuleProposals(client, target.moduleId) : listWorldProposals(client, target.worldId), enabled: Boolean(target.worldId) || Boolean(target.moduleId) });
}

/** Refresh dependent queries after the assistant changes the document collection. */
export const targetChangeKeys = (target: ConversationTarget) => [
  ...(target.moduleId ? [qk.module(target.moduleId), qk.modules()] : [qk.world(target.worldId), qk.worlds()]),
  qk.allDirectories(), qk.allEntities(), qk.authoringSession(), qk.authoringSessions(scopeKey(target)), qk.authoringProposals(scopeKey(target)),
];
