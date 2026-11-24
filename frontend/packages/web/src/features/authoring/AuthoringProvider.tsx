import { ApiError, cancelAuthoringReply, followAuthoringReply, newReplyId, readAuthoringSessionAfterDisconnect, streamAuthoringMessage, type AuthoringStreamEvent, type WorldDetail } from "@fireside/api-client";
import { FloatingPanel } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useMatch } from "react-router";
import { useRealtime } from "../../shared/api/connection";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { authoringKeys, targetChangeKeys, useAuthoringClient, useAuthoringSession, useAuthoringSessions } from "./api";
import { AuthoringContext, AuthoringDismissContext, AuthoringHostContext, AuthoringWorkspaceContext, type AuthoringHostBridge, type AuthoringHostCallbacks, type AuthoringWorkspace } from "./context";
import { AuthoringConversation, AuthoringControls } from "./AuthoringConversation";
import { belongsToTarget, cacheCompletedConversation, clearSourceContext, conversationKey, draftForLaunch, emptyConversationDraft, moveConversationDraft, recoverConversationReply, sameConversation, scopeKey, sessionTarget, targetBasePath, type ConversationDraft, type ConversationTarget } from "./conversationState";
import type { AuthoringDetail, AuthoringLaunch, AuthoringReply, AuthoringSession } from "./types";
import { clearPendingReply, loadPendingReply, savePendingReply } from "./pendingReply";
import { useConversationDrafts } from "./useConversationDrafts";
import { useModule } from "../../entities/modules/api";
import "./authoring.css";

// Keep panel state and the selected conversation in this tab. Conversation data lives on the server.
const PANEL_KEY = "fireside:assistant-panel";
interface PanelState { open: boolean; target: ConversationTarget }
function loadPanelState(): PanelState | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(PANEL_KEY) ?? "null");
    if (!value || typeof value !== "object" || !("target" in value) || !("open" in value)) return null;
    const { open, target } = value;
    if (typeof open !== "boolean" || !target || typeof target !== "object" || typeof (target as { worldId?: unknown }).worldId !== "string") return null;
    return { open, target: target as ConversationTarget };
  } catch { return null; }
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

/** Shared body rendered inside either the workspace unified right drawer or the standalone FloatingPanel. */
export function AuthoringDrawerBody() {
  return <div className="authoring-drawer-workspace"><AuthoringControls /><AuthoringConversation withEngine={false} /></div>;
}

/** Keep drafts and the one active network request above both presentation surfaces. */
export function AuthoringProvider({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const location = useLocation();
  const worldMatch = useMatch("/worlds/:worldId");
  const moduleMatch = useMatch("/modules/:moduleId");
  const client = useAuthoringClient();
  const rt = useRealtime();
  const qc = useQueryClient();
  const [restored] = useState(() => enabled ? loadPanelState() : null);
  const [drawerOpen, setDrawerOpen] = useState(restored?.open ?? false);
  const [storedTarget, setStoredTarget] = useState<ConversationTarget>(restored?.target ?? { worldId: "" });
  const hostCallbacks = useRef<AuthoringHostCallbacks | null>(null);
  const [hasHost, setHasHost] = useState(false);
  const [hostState, setHostState] = useState({ drawerOpen: false, assistantVisible: false });
  useEffect(() => { if (enabled) sessionStorage.setItem(PANEL_KEY, JSON.stringify({ open: drawerOpen, target: storedTarget })); }, [enabled, drawerOpen, storedTarget]);
  const [drafts, setDrafts] = useConversationDrafts(enabled);
  const [requestTarget, setRequestTarget] = useState<ConversationTarget | null>(null);
  const [activeReplyId, setActiveReplyId] = useState<string>();
  const [stopRequested, setStopRequested] = useState(false);
  const [streaming, setStreaming] = useState<StreamingReply>({ content: "", status: "" });
  const streamController = useRef<AbortController | null>(null);
  const requestLock = useRef(false);
  // Wait for each reply once per tab.
  const followed = useRef(new Set<string>());
  const active = enabled && (hasHost ? hostState.assistantVisible : drawerOpen);
  const worlds = useQuery({ queryKey: qk.worlds(), queryFn: () => client.GET<WorldDetail[]>("/worlds"), enabled: active });
  const target = storedTarget;
  const key = conversationKey(target);
  const moduleQuery = useModule(target.moduleId ?? "", active);
  const sessions = useAuthoringSessions(target, active);
  const detail = useAuthoringSession(target.sessionId, active);
  const draft = enabled ? drafts[key] ?? lostDraft(detail.data) : emptyConversationDraft;
  const sessionMismatch = Boolean(target.sessionId && detail.isSuccess && !belongsToTarget(detail.data.session, target));
  const currentWorld = worldMatch?.params.worldId;
  // Unmounting stops the client listener. Reattach through latest_reply on return.
  useEffect(() => () => { streamController.current?.abort(); }, []);

  const send = useAction(async (request: SendRequest): Promise<AuthoringReply> => {
    let nextTarget = request.target;
    let initialDetail: AuthoringDetail;
    if (nextTarget.sessionId) {
      initialDetail = await client.GET<AuthoringDetail>(`/authoring/sessions/${nextTarget.sessionId}`);
      if (!request.attach && !belongsToTarget(initialDetail.session, nextTarget)) throw new ApiError({ code: "E_VALIDATION", status: 400, detail: "The selected conversation belongs to a different authoring scope." });
    } else {
      const session = await client.POST<AuthoringSession>(`${targetBasePath(nextTarget)}/authoring/sessions`, { body: { title: request.draft.content.trim().slice(0, 60) } });
      initialDetail = { session, messages: [], proposals: [] };
      nextTarget = { ...nextTarget, sessionId: session.id };
      setRequestTarget(nextTarget);
      setDrafts((previous) => moveConversationDraft(previous, request.target, nextTarget));
      setStoredTarget((previous) => sameConversation(previous, request.target) ? nextTarget : previous);
      await qc.invalidateQueries({ queryKey: authoringKeys.sessions(scopeKey(nextTarget)) });
    }
    const sessionId = initialDetail.session.id;
    qc.setQueryData(authoringKeys.session(sessionId), initialDetail);
    const value = request.draft;
    const controller = new AbortController();
    streamController.current = controller;
    const onEvent = (event: AuthoringStreamEvent) => {
      setStreaming((previous) => event.type === "answer" ? { ...previous, content: event.content } : { ...previous, status: event.message });
    };
    try {
      if (request.attach) { setActiveReplyId(request.attach); return await followAuthoringReply(client, rt, sessionId, request.attach, onEvent, { signal: controller.signal }); }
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
          qc.setQueryData(authoringKeys.session(sessionId), saved);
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
      await cacheCompletedConversation(qc, authoringKeys.session(result.session.id), result, request.draft.content);
      const completedKey = conversationKey(sessionTarget(result.session));
      setDrafts((previous) => ({ ...previous, [completedKey]: { ...clearSourceContext(previous[completedKey] ?? emptyConversationDraft), content: "" } }));
      requestLock.current = false;
    },
    onError: () => { requestLock.current = false; void qc.invalidateQueries({ queryKey: ["authoring-session"] }); return true; },
  });
  const latestReply = detail.data?.latest_reply;
  // Reattach to an active reply after a reload or tab switch.
  useEffect(() => {
    if (!active || send.isPending || requestLock.current || !target.sessionId || latestReply?.status !== "running") return;
    if (followed.current.has(latestReply.reply_id)) return;
    followed.current.add(latestReply.reply_id);
    requestLock.current = true;
    setRequestTarget(target);
    setStreaming({ content: latestReply.answer, status: latestReply.status_message || "创作助手正在回复…" });
    send.mutate({ target, draft: { ...emptyConversationDraft, content: latestReply.content }, attach: latestReply.reply_id });
  }, [active, send, target, latestReply]);
  const updateDraft = (patch: Partial<ConversationDraft>) => { setDrafts((previous) => ({ ...previous, [key]: { ...(previous[key] ?? draft), ...patch } })); };
  const moveTo = (next: ConversationTarget) => {
    if (send.isPending) return;
    if (scopeKey(target) !== scopeKey(next)) setDrafts((previous) => {
      const fromUnbound = !target.worldId && !target.moduleId;
      return { ...previous, [key]: clearSourceContext(previous[key] ?? emptyConversationDraft), [conversationKey(next)]: clearSourceContext(previous[conversationKey(next)] ?? (fromUnbound ? previous[key] ?? draft : emptyConversationDraft)) };
    });
    setStoredTarget(next);
  };
  const showDrawer = () => {
    if (hostCallbacks.current) hostCallbacks.current.onOpen();
    else setDrawerOpen(true);
  };
  const dismiss = useCallback(() => {
    if (hostCallbacks.current) hostCallbacks.current.onClose();
    else setDrawerOpen(false);
  }, []);
  const openAssistant = useCallback((launch: AuthoringLaunch = {}) => {
    if (!enabled) return;
    const busyTarget = send.isPending ? requestTarget : null;
    const explicitScope = Boolean(launch.worldId) || Boolean(launch.moduleId);
    const moduleId = launch.moduleId ?? (launch.worldId ? undefined : moduleMatch?.params.moduleId);
    const worldId = moduleId ? "" : launch.worldId ?? currentWorld ?? "";
    const search = new URLSearchParams(location.search);
    const activeDoc = search.get("doc") ?? search.get("entity") ?? undefined;
    const routeEntityId = (moduleId || worldId) && activeDoc?.startsWith("ent_") ? activeDoc : undefined;
    const contextualLaunch: AuthoringLaunch = { ...(!explicitScope ? { entityId: routeEntityId } : {}), ...launch };
    const scope: ConversationTarget = { worldId, moduleId };
    const previous = scopeKey(target) === scopeKey(scope) ? target : scopeKey(storedTarget) === scopeKey(scope) ? storedTarget : scope;
    const next = busyTarget ?? { ...scope, sessionId: launch.sessionId ?? previous.sessionId };
    if (!busyTarget) setDrafts((all) => {
      const nextKey = conversationKey(next);
      const old = all[nextKey] ?? emptyConversationDraft;
      const sameContext = scopeKey(target) === scopeKey(next) && (explicitScope || old.entityId === routeEntityId);
      return { ...all, [nextKey]: draftForLaunch(sameContext ? old : clearSourceContext(old), contextualLaunch) };
    });
    setStoredTarget(next);
    if (hostCallbacks.current) hostCallbacks.current.onOpen();
    else setDrawerOpen(true);
  }, [enabled, send.isPending, requestTarget, currentWorld, moduleMatch?.params.moduleId, target, storedTarget, setDrafts, location.search]);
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
  const hostBridge = useMemo<AuthoringHostBridge>(() => ({ registerHost, setHostState: updateHostState }), [registerHost, updateHostState]);
  useEffect(() => {
    if (!enabled) return;
    const shortcut = (event: KeyboardEvent) => {
      if (!event.isComposing && (event.metaKey || event.ctrlKey) && event.shiftKey && event.key.toLowerCase() === "k") {
        event.preventDefault();
        const isOpen = hasHost ? hostState.assistantVisible : drawerOpen;
        if (isOpen) dismiss();
        else openAssistant();
      }
    };
    window.addEventListener("keydown", shortcut);
    return () => { window.removeEventListener("keydown", shortcut); };
  }, [enabled, hasHost, hostState.assistantVisible, drawerOpen, dismiss, openAssistant]);
  const validWorld = target.moduleId ? moduleQuery.isSuccess : Boolean(worlds.data?.some((world) => world.id === target.worldId));
  const validSession = !target.sessionId || (detail.isSuccess && belongsToTarget(detail.data.session, target));
  const canSend = enabled && validWorld && validSession && !send.isPending && Boolean(draft.content.trim()) && (!draft.webSearch || Boolean(draft.searchQuery.trim()));
  const requestHere = Boolean(requestTarget && sameConversation(requestTarget, target));
  const completedHere = Boolean(streaming.completedMessageId && detail.data?.messages.some((message) => message.id === streaming.completedMessageId));
  const sendingHere = requestHere && send.isPending && !completedHere;
  const workspace: AuthoringWorkspace = {
    replyId: requestHere ? activeReplyId : undefined,
    completedMessageId: requestHere ? streaming.completedMessageId : undefined,
    stop: () => { if (activeReplyId && send.isPending) { cancelAuthoringReply(rt, activeReplyId); setStopRequested(true); } }, canStop: Boolean(activeReplyId) && sendingHere && !stopRequested, stopping: stopRequested && sendingHere,
    enabled, target, worlds, module: moduleQuery, sessions, detail, draft, updateDraft, busy: send.isPending, sendingHere, sentContent: send.variables?.draft.content.trim() ?? "", pendingUserVisible: requestHere && (send.isPending || send.isError) && !completedHere, streamingContent: requestHere ? streaming.content : "", streamingStatus: requestHere ? streaming.status : "", sendError: requestHere ? send.error : null, canSend, sessionMismatch,
    submit: () => {
      if (!canSend || requestLock.current) return;
      requestLock.current = true;
      setActiveReplyId(undefined); setStopRequested(false);
      setDrafts(previous => ({ ...previous, [key]: draft }));
      setRequestTarget(target); setStreaming({ content: "", status: target.sessionId ? "正在连接创作助手…" : "正在创建会话…" });
      send.mutate({ target, draft });
    },
    changeWorld: (worldId) => { moveTo({ worldId }); },
    changeModule: (moduleId) => { moveTo({ worldId: "", moduleId }); },
    changeSession: (sessionId) => { moveTo({ ...target, sessionId: sessionId || undefined }); },
    newConversation: () => { if (send.isPending) return; const next = { ...target, sessionId: undefined }; setDrafts((previous) => ({ ...previous, [conversationKey(next)]: emptyConversationDraft })); moveTo(next); },
    showPage: showDrawer, showDrawer,
  };
  const inWorkspaceRoute = Boolean(worldMatch ?? moduleMatch);
  const floatingDocked = enabled && drawerOpen && !hasHost && !inWorkspaceRoute;
  useEffect(() => {
    document.documentElement.classList.toggle("assistant-docked", floatingDocked);
    return () => { document.documentElement.classList.remove("assistant-docked"); };
  }, [floatingDocked]);
  const surface = floatingDocked ? <FloatingPanel title="创作助手" docked onClose={() => { setDrawerOpen(false); }}><AuthoringDrawerBody /></FloatingPanel> : null;
  return <AuthoringHostContext value={hostBridge}><AuthoringContext value={openAssistant}><AuthoringDismissContext value={dismiss}><AuthoringWorkspaceContext value={workspace}>{children}{surface}</AuthoringWorkspaceContext></AuthoringDismissContext></AuthoringContext></AuthoringHostContext>;
}
