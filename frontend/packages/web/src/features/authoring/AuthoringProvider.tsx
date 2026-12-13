import { qk } from "@/shared/api/qk";
import { persistence, storageKeys } from "@/shared/persistence.ts";
import { createModuleSession, createWorldSession, getAuthoringSession } from "@/entities/authoring";
import { ApiError, cancelAuthoringReply, followAuthoringReply, newReplyId, readAuthoringSessionAfterDisconnect, streamAuthoringMessage, type AuthoringStreamEvent } from "@fireside/api-client";
import { isJsonObject } from "@fireside/domain";
import { type UseQueryResult, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useRealtime } from "@/shared/api/connection";
import { useAction } from "@/entities/mutations";
import { targetChangeKeys, useAuthoringClient, useAuthoringSession, useAuthoringSessions } from "./api";
import { AuthoringContext, AuthoringDismissContext, AuthoringHostContext, AuthoringWorkspaceContext, type AuthoringEditorContext, type AuthoringHostBridge, type AuthoringHostCallbacks, type AuthoringQuery, type AuthoringWorkspace } from "./context";
import { AuthoringConversation, AuthoringControls } from "./AuthoringConversation";
import { belongsToTarget, cacheCompletedConversation, clearSourceContext, conversationKey, draftForLaunch, effectiveEntityId, emptyConversationDraft, moveConversationDraft, recoverConversationReply, sameConversation, scopeKey, sessionTarget, targetForEditorContext, type ConversationDraft, type ConversationTarget } from "./conversationState";
import { formatAuthoringStatus } from "./model";
import type { AuthoringDetail, AuthoringLaunch, AuthoringReply } from "./types";
import { clearPendingReply, loadPendingReply, savePendingReply } from "./pendingReply";
import { useConversationDrafts } from "./useConversationDrafts";
import "./authoring.module.css";

// Remember the selected conversation per workspace scope in this tab. Conversation data lives on the server.
const SESSIONS_KEY = storageKeys.sessions;

const scopeSessions = persistence.session.json(SESSIONS_KEY, (value): Record<string, string> => {
  if (!isJsonObject(value)) return {};

  return Object.fromEntries(
    Object.entries(value).filter((entry): entry is [string, string] => typeof entry[1] === "string" && Boolean(entry[1])),
  );
});

/** Attach to a reply already being generated without resubmitting the request. */
interface SendRequest { target: ConversationTarget; draft: ConversationDraft; attach?: string }

interface StreamingReply { content: string; status: string; completedMessageId?: string }

/** Restore the draft if a server restart interrupted a reply before it was saved. */
function lostDraft(detail: AuthoringDetail | undefined): ConversationDraft {
  const pending = loadPendingReply();

  if (!detail || pending?.sessionId !== detail.session.id) return emptyConversationDraft;
  const latest = detail.latest_reply?.reply_id === pending.replyId ? detail.latest_reply : undefined;

  if (latest?.status === "running" || latest?.status === "succeeded") return emptyConversationDraft;
  const saved = detail.messages.some((message) => message.role === "user" && message.content === pending.draft.content.trim());

  return saved ? emptyConversationDraft : pending.draft;
}

/** Shared body rendered inside the workspace assistant overlay. */
export function AuthoringDrawerBody() {
  return <div className="authoring-drawer-workspace"><AuthoringControls /><AuthoringConversation withEngine={false} /></div>;
}

/** Keep drafts and the one active network request above the workspace assistant overlay. */
function useAuthoringQuery<T>({ data, error, isPending, isError, isSuccess, isFetching, refetch }: UseQueryResult<T>): AuthoringQuery<T> {
  return useMemo(() => ({ data, error, isPending, isError, isSuccess, isFetching, refetch }),
    [data, error, isPending, isError, isSuccess, isFetching, refetch]);
}

export function AuthoringProvider({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const client = useAuthoringClient();
  const rt = useRealtime();
  const qc = useQueryClient();
  const [sessionsByScope, setSessionsByScope] = useState<Record<string, string>>(() => scopeSessions.read());
  const hostCallbacks = useRef<AuthoringHostCallbacks | null>(null);
  const [hasHost, setHasHost] = useState(false);
  const [hostState, setHostState] = useState({ drawerOpen: false, assistantVisible: false });
  const [editorContext, setEditorContext] = useState<AuthoringEditorContext | null>(null);
  useEffect(() => {
    scopeSessions.write(sessionsByScope);
  }, [sessionsByScope]);
  const [drafts, setDrafts] = useConversationDrafts(enabled);
  const [requestTarget, setRequestTarget] = useState<ConversationTarget | null>(null);
  const [activeReplyId, setActiveReplyId] = useState<string>();
  const [stopRequested, setStopRequested] = useState(false);
  const [streaming, setStreaming] = useState<StreamingReply>({ content: "", status: "" });
  const streamController = useRef<AbortController | null>(null);
  const requestLock = useRef(false);
  // Wait for each reply once per tab.
  const followed = useRef(new Set<string>());

  const contextWorldId = editorContext?.worldId ?? "";
  const contextModuleId = editorContext?.moduleId;
  const hasContext = Boolean(editorContext);

  const baseTarget = useMemo<ConversationTarget>(
    () => (hasContext ? targetForEditorContext({ worldId: contextWorldId, moduleId: contextModuleId }) : { worldId: "" }),
    [hasContext, contextWorldId, contextModuleId],
  );

  const currentScopeKey = scopeKey(baseTarget);
  const rememberedSessionId = hasContext ? sessionsByScope[currentScopeKey] : undefined;

  const target = useMemo<ConversationTarget>(
    () => (rememberedSessionId ? { ...baseTarget, sessionId: rememberedSessionId } : baseTarget),
    [baseTarget, rememberedSessionId],
  );

  const active = enabled && hasHost && hostState.assistantVisible;
  const key = conversationKey(target);
  const sessions = useAuthoringQuery(useAuthoringSessions(target, active));
  const detail = useAuthoringSession(target.sessionId, active);
  const detailView = useAuthoringQuery(detail);
  const savedDraft = Object.hasOwn(drafts, key) ? drafts[key] : undefined;
  const draft = useMemo(() => enabled ? savedDraft ?? lostDraft(detail.data) : emptyConversationDraft, [enabled, savedDraft, detail.data]);
  const sessionMismatch = Boolean(target.sessionId && detail.isSuccess && !belongsToTarget(detail.data.session, target));
  const activeEntityId = effectiveEntityId(draft, editorContext?.document?.id);

  // Unmounting stops the client listener. Reattach through latest_reply on return.
  useEffect(() => () => { streamController.current?.abort(); }, []);

  const setScopeSession = useCallback((scope: ConversationTarget, sessionId?: string) => {
    const id = scopeKey(scope);
    setSessionsByScope((previous) => {
      if (!sessionId) {
        if (!Object.hasOwn(previous, id)) return previous;

        return Object.fromEntries(Object.entries(previous).filter(([k]) => k !== id));
      }

      return previous[id] === sessionId ? previous : { ...previous, [id]: sessionId };
    });
  }, []);

  const send = useAction(async (request: SendRequest): Promise<AuthoringReply> => {
    let nextTarget = request.target;
    let initialDetail: AuthoringDetail;

    if (nextTarget.sessionId) {
      initialDetail = await getAuthoringSession(client, nextTarget.sessionId);

      if (!request.attach && !belongsToTarget(initialDetail.session, nextTarget)) throw new ApiError({ code: "E_VALIDATION", status: 400, detail: "The selected conversation belongs to a different authoring scope." });
    } else {
      const session = await (nextTarget.moduleId ? createModuleSession(client, nextTarget.moduleId, { title: request.draft.content.trim().slice(0, 60) }) : createWorldSession(client, nextTarget.worldId, { title: request.draft.content.trim().slice(0, 60) }));
      initialDetail = { session, messages: [], proposals: [] };
      nextTarget = { ...nextTarget, sessionId: session.id };
      setRequestTarget(nextTarget);
      setDrafts((previous) => moveConversationDraft(previous, request.target, nextTarget));
      setScopeSession(nextTarget, session.id);
      await qc.invalidateQueries({ queryKey: qk.authoringSessions(scopeKey(nextTarget)) });
    }

    const sessionId = initialDetail.session.id;
    qc.setQueryData(qk.authoringSession(sessionId), initialDetail);
    const value = request.draft;
    const controller = new AbortController();
    streamController.current = controller;

    const onEvent = (event: AuthoringStreamEvent) => {
      setStreaming((previous) => event.type === "answer" ? { ...previous, content: event.content } : { ...previous, status: formatAuthoringStatus(event) });
    };

    try {
      if (request.attach) {
        setActiveReplyId(request.attach);

        return await followAuthoringReply(client, rt, sessionId, request.attach, onEvent, { signal: controller.signal });
      }

      const replyId = newReplyId();
      setActiveReplyId(replyId); setStopRequested(false);
      followed.current.add(replyId);
      savePendingReply({ replyId, ...nextTarget, sessionId, draft: value });

      const body = {
        content: value.content.trim(), mode: value.mode, selected_text: value.selectedText ?? "", entity_id: value.entityId, web_search: value.webSearch, search_query: value.webSearch ? value.searchQuery.trim() : "",
      };

      return await streamAuthoringMessage(client, rt, sessionId, body, onEvent, { signal: controller.signal, replyId });
    } catch (error) {
      if (error instanceof ApiError && (error.code === "C_NETWORK" || error.code === "C_TIMEOUT")) {
        const saved = await readAuthoringSessionAfterDisconnect(client, sessionId, controller.signal);
        const recovered = saved && recoverConversationReply(initialDetail, saved, value.content);

        if (recovered) {
          qc.setQueryData(qk.authoringSession(sessionId), saved);

          return recovered;
        }
      }

      throw error;
    } finally {
      if (streamController.current === controller) streamController.current = null;
    }
  }, {
    invalidate: (result) => targetChangeKeys(sessionTarget(result.session)),
    onSuccess: async (result, request) => {
      const pending = loadPendingReply();

      if (pending?.sessionId === result.session.id) clearPendingReply(pending.replyId);
      setStreaming((previous) => ({ ...previous, completedMessageId: result.message.id }));
      await cacheCompletedConversation(qc, qk.authoringSession(result.session.id), result, request.draft.content);
      const completedKey = conversationKey(sessionTarget(result.session));
      setDrafts((previous) => ({ ...previous, [completedKey]: { ...clearSourceContext(previous[completedKey] ?? emptyConversationDraft), content: "" } }));
      requestLock.current = false;
    },
    onError: () => {
      requestLock.current = false;
      void qc.invalidateQueries({ queryKey: qk.authoringSession() });

      return true;
    },
  });

  const { mutate, variables, error: requestError, isPending: sending, isError: sendFailed } = send;
  const latestReply = detail.data?.latest_reply;
  // Reattach to an active reply after a reload or tab switch.
  useEffect(() => {
    if (!active || sending || requestLock.current || !target.sessionId || latestReply?.status !== "running") return;

    if (followed.current.has(latestReply.reply_id)) return;
    followed.current.add(latestReply.reply_id);
    requestLock.current = true;
    setRequestTarget(target);
    const hasStatus = Boolean(latestReply.status_code) || Boolean(latestReply.status_message);
    setStreaming({
      content: latestReply.answer,
      status: hasStatus
        ? formatAuthoringStatus({
            message: latestReply.status_message,
            code: latestReply.status_code ?? undefined,
            args: latestReply.status_args ?? undefined,
          })
        : "创作助手正在回复…",
    });
    mutate({ target, draft: { ...emptyConversationDraft, content: latestReply.content }, attach: latestReply.reply_id });
  }, [active, sending, mutate, target, latestReply]);

  const updateDraft = useCallback((patch: Partial<ConversationDraft>) => {
    setDrafts(previous => ({ ...previous, [key]: { ...(previous[key] ?? draft), ...patch } }));
  }, [draft, key, setDrafts]);

  const showDrawer = useCallback(() => {
    if (enabled && hostCallbacks.current) hostCallbacks.current.onOpen();
  }, [enabled]);

  const dismiss = useCallback(() => {
    hostCallbacks.current?.onClose();
  }, []);

  const openAssistant = useCallback((launch: AuthoringLaunch = {}) => {
    if (!enabled || !hostCallbacks.current) return;

    if (!sending) {
      const next: ConversationTarget = launch.sessionId ? { ...baseTarget, sessionId: launch.sessionId } : target;

      if (launch.sessionId) setScopeSession(baseTarget, launch.sessionId);

      if (launch.prompt !== undefined || launch.selectedText !== undefined || launch.entityId !== undefined || launch.mode !== undefined) {
        setDrafts((all) => {
          const nextKey = conversationKey(next);
          const old = all[nextKey] ?? emptyConversationDraft;

          return { ...all, [nextKey]: draftForLaunch(old, launch) };
        });
      }
    }

    hostCallbacks.current.onOpen();
  }, [enabled, sending, baseTarget, target, setScopeSession, setDrafts]);

  const registerHost = useCallback((callbacks: AuthoringHostCallbacks) => {
    hostCallbacks.current = callbacks;
    setHasHost(true);

    return () => {
      if (hostCallbacks.current === callbacks) {
        hostCallbacks.current = null;
        setHasHost(false);
        setHostState({ drawerOpen: false, assistantVisible: false });
      }
    };
  }, []);

  const updateHostState = useCallback((next: { drawerOpen: boolean; assistantVisible: boolean }) => {
    setHostState((prev) => (prev.drawerOpen === next.drawerOpen && prev.assistantVisible === next.assistantVisible ? prev : next));
  }, []);

  const updateEditorContext = useCallback((next: AuthoringEditorContext | null) => {
    setEditorContext((prev) => {
      if (prev === next) return prev;

      if (!prev || !next) return next;

      if (
        prev.scope === next.scope
        && prev.worldId === next.worldId
        && prev.moduleId === next.moduleId
        && prev.workspaceTitle === next.workspaceTitle
        && prev.document?.id === next.document?.id
        && prev.document?.name === next.document?.name
      ) return prev;

      return next;
    });
  }, []);

  const hostBridge = useMemo<AuthoringHostBridge>(
    () => ({ registerHost, setHostState: updateHostState, setEditorContext: updateEditorContext }),
    [registerHost, updateHostState, updateEditorContext],
  );

  useEffect(() => {
    if (!enabled || !hasHost) return;

    const shortcut = (event: KeyboardEvent) => {
      if (!event.isComposing && (event.metaKey || event.ctrlKey) && event.shiftKey && event.key.toLowerCase() === "k") {
        event.preventDefault();

        if (hostState.assistantVisible) dismiss();
        else openAssistant();
      }
    };

    window.addEventListener("keydown", shortcut);

    return () => { window.removeEventListener("keydown", shortcut); };
  }, [enabled, hasHost, hostState.assistantVisible, dismiss, openAssistant]);
  const hasTarget = hasContext && (Boolean(target.moduleId) || Boolean(target.worldId));
  const validSession = !target.sessionId || (detail.isSuccess && belongsToTarget(detail.data.session, target));
  const canSend = enabled && hasTarget && validSession && !sending && Boolean(draft.content.trim()) && (!draft.webSearch || Boolean(draft.searchQuery.trim()));
  const requestHere = Boolean(requestTarget && sameConversation(requestTarget, target));
  const completedHere = Boolean(streaming.completedMessageId && detail.data?.messages.some((message) => message.id === streaming.completedMessageId));
  const sendingHere = requestHere && sending && !completedHere;

  const sentContent = variables?.draft.content.trim() ?? "";

  const workspace = useMemo<AuthoringWorkspace>(() => ({
    enabled, open: active, context: editorContext, target, sessions, detail: detailView, draft, updateDraft,
    busy: sending, sendingHere, sentContent, canSend, sessionMismatch,
    replyId: requestHere ? activeReplyId : undefined,
    completedMessageId: requestHere ? streaming.completedMessageId : undefined,
    streamingContent: requestHere ? streaming.content : "",
    streamingStatus: requestHere ? streaming.status : "",
    pendingUserVisible: requestHere && (sending || sendFailed) && !completedHere,
    sendError: requestHere ? requestError : null,
    canStop: Boolean(activeReplyId) && sendingHere && !stopRequested,
    stopping: stopRequested && sendingHere,
    stop: () => {
      if (activeReplyId && sending) {
        cancelAuthoringReply(rt, activeReplyId);
        setStopRequested(true);
      }
    },
    submit: () => {
      if (!canSend || requestLock.current) return;
      requestLock.current = true;
      setActiveReplyId(undefined);
      setStopRequested(false);
      setDrafts(previous => ({ ...previous, [key]: draft }));
      setRequestTarget(target);
      setStreaming({ content: "", status: target.sessionId ? "正在连接创作助手…" : "正在创建会话…" });
      mutate({ target, draft: { ...draft, entityId: activeEntityId } });
    },
    changeSession: sessionId => { if (!sending) setScopeSession(baseTarget, sessionId || undefined); },
    newConversation: () => {
      if (sending) return;
      const nextKey = conversationKey({ ...baseTarget, sessionId: undefined });
      setDrafts(previous => ({ ...previous, [nextKey]: emptyConversationDraft }));
      setScopeSession(baseTarget, undefined);
    },
    showPage: showDrawer, showDrawer,
  }), [
    enabled, active, editorContext, target, sessions, detailView, draft, updateDraft, sending, sendingHere,
    sentContent, canSend, sessionMismatch, requestHere, activeReplyId, streaming, sendFailed, completedHere,
    requestError, stopRequested, rt, setDrafts, key, mutate, activeEntityId, setScopeSession, baseTarget, showDrawer,
  ]);

  return <AuthoringHostContext value={hostBridge}><AuthoringContext value={openAssistant}><AuthoringDismissContext value={dismiss}><AuthoringWorkspaceContext value={workspace}>{children}</AuthoringWorkspaceContext></AuthoringDismissContext></AuthoringContext></AuthoringHostContext>;
}
