import { createContext, useContext } from "react";
import type { WorldSummary } from "@fireside/api-client";
import type { UseQueryResult } from "@tanstack/react-query";
import type { AuthoringDetail, AuthoringLaunch, AuthoringSession } from "./types";
import type { ConversationDraft, ConversationTarget } from "./conversationState";

export const AuthoringContext = createContext<(launch?: AuthoringLaunch) => void>(() => undefined);
export const useAuthoring = () => useContext(AuthoringContext);
export const AuthoringDismissContext = createContext<() => void>(() => undefined);
export const useAuthoringDismiss = () => useContext(AuthoringDismissContext);

export interface AuthoringWorkspace {
  enabled: boolean;
  target: ConversationTarget;
  worlds: UseQueryResult<WorldSummary[]>;
  sessions: UseQueryResult<AuthoringSession[]>;
  detail: UseQueryResult<AuthoringDetail>;
  draft: ConversationDraft;
  updateDraft: (patch: Partial<ConversationDraft>) => void;
  busy: boolean;
  sendingHere: boolean;
  sentContent: string;
  pendingUserVisible: boolean;
  streamingContent: string;
  streamingStatus: string;
  sendError: unknown;
  canSend: boolean;
  sessionMismatch: boolean;
  submit: () => void;
  changeWorld: (id: string) => void;
  changeSession: (id: string) => void;
  newConversation: () => void;
  showPage: () => void;
  showDrawer: () => void;
}
export const AuthoringWorkspaceContext = createContext<AuthoringWorkspace | null>(null);
export function useAuthoringWorkspace() {
  const workspace = useContext(AuthoringWorkspaceContext);
  if (!workspace) throw new Error("AuthoringWorkspace must be used within AuthoringProvider");
  return workspace;
}
