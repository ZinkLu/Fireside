import { createContext, useContext } from "react";
import type { WorldDetail } from "@fireside/api-client";
import type { UseQueryResult } from "@tanstack/react-query";
import type { AuthoringDetail, AuthoringLaunch, AuthoringSession } from "./types";
import type { ConversationDraft, ConversationTarget } from "./conversationState";
import type { ModuleWorkspace } from "@fireside/api-client";

export const AuthoringContext = createContext<(launch?: AuthoringLaunch) => void>(() => undefined);
export const useAuthoring = () => useContext(AuthoringContext);
export const AuthoringDismissContext = createContext<() => void>(() => undefined);
export const useAuthoringDismiss = () => useContext(AuthoringDismissContext);
/** Whether the assistant or unified right inspector occupies a side column beside the current page. */

export interface AuthoringHostCallbacks {
  onOpen: () => void;
  onClose: () => void;
}

export interface AuthoringHostBridge {
  registerHost: (callbacks: AuthoringHostCallbacks) => () => void;
  setHostState: (state: { drawerOpen: boolean; assistantVisible: boolean }) => void;
}

const NOOP_HOST: AuthoringHostBridge = {
  registerHost: () => () => undefined,
  setHostState: () => undefined,
};
export const AuthoringHostContext = createContext<AuthoringHostBridge>(NOOP_HOST);
export const useAuthoringHost = () => useContext(AuthoringHostContext);

export interface AuthoringWorkspace {
  enabled: boolean;
  target: ConversationTarget;
  worlds: UseQueryResult<WorldDetail[]>;
  module: UseQueryResult<ModuleWorkspace>;
  sessions: UseQueryResult<AuthoringSession[]>;
  detail: UseQueryResult<AuthoringDetail>;
  draft: ConversationDraft;
  updateDraft: (patch: Partial<ConversationDraft>) => void;
  busy: boolean;
  sendingHere: boolean;
  replyId?: string;
  completedMessageId?: string;
  sentContent: string;
  pendingUserVisible: boolean;
  streamingContent: string;
  streamingStatus: string;
  sendError: unknown;
  canSend: boolean;
  sessionMismatch: boolean;
  submit: () => void;
  stop: () => void;
  canStop: boolean;
  stopping: boolean;
  changeWorld: (id: string) => void;
  changeModule: (id: string) => void;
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
