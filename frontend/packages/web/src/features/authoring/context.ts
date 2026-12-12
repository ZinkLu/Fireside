import { createContext, useContext } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import type { AuthoringDetail, AuthoringLaunch, AuthoringSession } from "./types";
import type { ConversationDraft, ConversationTarget } from "./conversationState";

export type AuthoringScopeKind = "world" | "module" | "rule";

export interface AuthoringEditorContext {
  scope: AuthoringScopeKind;
  worldId: string;
  moduleId?: string;
  workspaceTitle: string;
  document: { id: string; name: string } | null;
}

export const AuthoringContext = createContext<(launch?: AuthoringLaunch) => void>(() => undefined);
export const useAuthoring = () => useContext(AuthoringContext);
export const AuthoringDismissContext = createContext<() => void>(() => undefined);
export const useAuthoringDismiss = () => useContext(AuthoringDismissContext);

export interface AuthoringHostCallbacks {
  onOpen: () => void;
  onClose: () => void;
}

export interface AuthoringHostBridge {
  registerHost: (callbacks: AuthoringHostCallbacks) => () => void;
  setHostState: (state: { drawerOpen: boolean; assistantVisible: boolean }) => void;
  setEditorContext: (context: AuthoringEditorContext | null) => void;
}

const NOOP_HOST: AuthoringHostBridge = {
  registerHost: () => () => undefined,
  setHostState: () => undefined,
  setEditorContext: () => undefined,
};

export const AuthoringHostContext = createContext<AuthoringHostBridge>(NOOP_HOST);
export const useAuthoringHost = () => useContext(AuthoringHostContext);

export type AuthoringQuery<T> = Pick<UseQueryResult<T>, "data" | "error" | "isPending" | "isError" | "isSuccess" | "isFetching" | "refetch">;

export interface AuthoringWorkspace {
  enabled: boolean;
  open: boolean;
  context: AuthoringEditorContext | null;
  target: ConversationTarget;
  sessions: AuthoringQuery<AuthoringSession[]>;
  detail: AuthoringQuery<AuthoringDetail>;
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
