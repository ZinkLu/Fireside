import { qk } from "../../shared/api/qk";
import { persistence, storageKeys } from "../../shared/persistence.ts";
import { createModuleSession, createWorldSession, getAuthoringSession } from "../../entities/authoring/api";
import { ApiError, cancelAuthoringReply, followAuthoringReply, newReplyId, readAuthoringSessionAfterDisconnect, streamAuthoringMessage, type AuthoringStreamEvent } from "@fireside/api-client";
import { isJsonObject } from "@fireside/domain";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useRealtime } from "../../shared/api/connection";
import { useAction } from "../../shared/api/useAction";
import { targetChangeKeys, useAuthoringClient, useAuthoringSession, useAuthoringSessions } from "./api";
import { AuthoringContext, AuthoringDismissContext, AuthoringHostContext, AuthoringWorkspaceContext, type AuthoringEditorContext, type AuthoringHostBridge, type AuthoringHostCallbacks, type AuthoringWorkspace } from "./context";
import { AuthoringConversation, AuthoringControls } from "./AuthoringConversation";
import { belongsToTarget, cacheCompletedConversation, clearSourceContext, conversationKey, draftForLaunch, effectiveEntityId, emptyConversationDraft, moveConversationDraft, recoverConversationReply, sameConversation, scopeKey, sessionTarget, targetForEditorContext, type ConversationDraft, type ConversationTarget } from "./conversationState";
import { formatAuthoringStatus } from "./model";
import type { AuthoringDetail, AuthoringLaunch, AuthoringReply } from "./types";
import { clearPendingReply, loadPendingReply, savePendingReply } from "./pendingReply";
import { useConversationDrafts } from "./useConversationDrafts";
import "./authoring.css";

// Remember the selected conversation per workspace scope in this tab. Conversation data lives on the server.
const SESSIONS_KEY = storageKeys.sessions;

function loadSessionsByScope(): Record<string, string> {
  try {
    const value: unknown = JSON.parse(persistence.session.getItem(SESSIONS_KEY) ?? "null");

    if (!isJsonObject(value)) return {};

    return Object.fromEntries(
      Object.entries(value).filter((entry): entry is [string, string] => typeof entry[1] === "string" && Boolean(entry[1])),
    );
  } catch { return {}; }
}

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
export function AuthoringProvider({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const client = useAuthoringClient();
  const rt = useRealtime();
  const qc = useQueryClient();
  const [sessionsByScope, setSessionsByScope] = useState<Record<string, string>>(loadSessionsByScope);
  const hostCallbacks = useRef<AuthoringHostCallbacks | null>(null);
  const [hasHost, setHasHost] = useState(false);
  const [hostState, setHostState] = useState({ drawerOpen: false, assistantVisible: false });
  const [editorContext, setEditorContext] = useState<AuthoringEditorContext | null>(null);
  useEffect(() => {
    try { persistence.session.setItem(SESSIONS_KEY, JSON.stringify(sessionsByScope)); } catch { /* ignore storage errors */ }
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
  const sessions = useAuthoringSessions(target, active);
  const detail = useAuthoringSession(target.sessionId, active);
  const draft = enabled ? drafts[key] ?? lostDraft(detail.data) : emptyConversationDraft;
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

  const latestReply = detail.data?.latest_reply;
  // Reattach to an active reply after a reload or tab switch.
  useEffect(() => {
    if (!active || send.isPending || requestLock.current || !target.sessionId || latestReply?.status !== "running") return;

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
    send.mutate({ target, draft: { ...emptyConversationDraft, content: latestReply.content }, attach: latestReply.reply_id });
  }, [active, send, target, latestReply]);
  const updateDraft = (patch: Partial<ConversationDraft>) => { setDrafts((previous) => ({ ...previous, [key]: { ...(previous[key] ?? draft), ...patch } })); };

  const showDrawer = () => {
    if (enabled && hostCallbacks.current) hostCallbacks.current.onOpen();
  };

  const dismiss = useCallback(() => {
    hostCallbacks.current?.onClose();
  }, []);

  const openAssistant = useCallback((launch: AuthoringLaunch = {}) => {
    if (!enabled || !hostCallbacks.current) return;

    if (!send.isPending) {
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
  }, [enabled, send.isPending, baseTarget, target, setScopeSession, setDrafts]);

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
  const canSend = enabled && hasTarget && validSession && !send.isPending && Boolean(draft.content.trim()) && (!draft.webSearch || Boolean(draft.searchQuery.trim()));
  const requestHere = Boolean(requestTarget && sameConversation(requestTarget, target));
  const completedHere = Boolean(streaming.completedMessageId && detail.data?.messages.some((message) => message.id === streaming.completedMessageId));
  const sendingHere = requestHere && send.isPending && !completedHere;

  const workspace: AuthoringWorkspace = {
    replyId: requestHere ? activeReplyId : undefined,
    completedMessageId: requestHere ? streaming.completedMessageId : undefined,
    stop: () => { if (activeReplyId && send.isPending) { cancelAuthoringReply(rt, activeReplyId); setStopRequested(true); } }, canStop: Boolean(activeReplyId) && sendingHere && !stopRequested, stopping: stopRequested && sendingHere,
    enabled, open: active, context: editorContext, target, sessions, detail, draft, updateDraft, busy: send.isPending, sendingHere, sentContent: send.variables?.draft.content.trim() ?? "", pendingUserVisible: requestHere && (send.isPending || send.isError) && !completedHere, streamingContent: requestHere ? streaming.content : "", streamingStatus: requestHere ? streaming.status : "", sendError: requestHere ? send.error : null, canSend, sessionMismatch,
    submit: () => {
      if (!canSend || requestLock.current) return;
      requestLock.current = true;
      setActiveReplyId(undefined); setStopRequested(false);
      const submittedDraft: ConversationDraft = { ...draft, entityId: activeEntityId };
      setDrafts(previous => ({ ...previous, [key]: draft }));
      setRequestTarget(target); setStreaming({ content: "", status: target.sessionId ? "正在连接创作助手…" : "正在创建会话…" });
      send.mutate({ target, draft: submittedDraft });
    },
    changeSession: (sessionId) => { if (!send.isPending) setScopeSession(baseTarget, sessionId || undefined); },
    newConversation: () => { if (send.isPending) return; const next = { ...baseTarget, sessionId: undefined }; setDrafts((previous) => ({ ...previous, [conversationKey(next)]: emptyConversationDraft })); setScopeSession(baseTarget, undefined); },
    showPage: showDrawer, showDrawer,
  };

  return <AuthoringHostContext value={hostBridge}><AuthoringContext value={openAssistant}><AuthoringDismissContext value={dismiss}><AuthoringWorkspaceContext value={workspace}>{children}</AuthoringWorkspaceContext></AuthoringDismissContext></AuthoringContext></AuthoringHostContext>;
}
