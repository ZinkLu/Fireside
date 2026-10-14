import { ApiError, readAuthoringSessionAfterDisconnect, streamAuthoringMessage, type ChannelSummary, type WorldSummary } from "@fireside/api-client";
import { Button, Drawer } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation, useMatch, useNavigate } from "react-router";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { Icon } from "../../shared/ui/Icon";
import { authoringKeys, useAuthoringClient, useAuthoringSession, useAuthoringSessions } from "./api";
import { AuthoringContext, AuthoringDismissContext, AuthoringWorkspaceContext, type AuthoringWorkspace } from "./context";
import { AuthoringConversation, AuthoringEngine, AuthoringWorldSelect, AuthoringSessionSelect } from "./AuthoringConversation";
import { assistantUrl, belongsToWorld, cacheCompletedConversation, clearSourceContext, conversationKey, draftForLaunch, emptyConversationDraft, moveConversationDraft, recoverConversationReply, sameConversation, targetFromSearch, type ConversationDraft, type ConversationTarget } from "./conversationState";
import type { AuthoringDetail, AuthoringLaunch, AuthoringReply, AuthoringSession } from "./types";
import "./authoring.css";

interface SendRequest { target: ConversationTarget; draft: ConversationDraft }
interface StreamingReply { content: string; status: string; completedMessageId?: string }

/** Keep drafts and the one active network request above both presentation surfaces. */
export function AuthoringProvider({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const navigate = useNavigate();
  const location = useLocation();
  const onPage = location.pathname === "/assistant";
  const worldMatch = useMatch("/worlds/:worldId/*");
  const channelMatch = useMatch("/channels/:channelId/*");
  const client = useAuthoringClient();
  const qc = useQueryClient();
  const channels = useQuery({ queryKey: ["authoring-current-channel", channelMatch?.params.channelId], queryFn: () => client.GET<ChannelSummary>(`/channels/${String(channelMatch?.params.channelId)}`), enabled: enabled && Boolean(channelMatch?.params.channelId) });
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [storedTarget, setStoredTarget] = useState<ConversationTarget>({ worldId: "" });
  const [drafts, setDrafts] = useState<Record<string, ConversationDraft>>({});
  const [requestTarget, setRequestTarget] = useState<ConversationTarget | null>(null);
  const [streaming, setStreaming] = useState<StreamingReply>({ content: "", status: "" });
  const streamController = useRef<AbortController | null>(null);
  const requestLock = useRef(false);
  const returnPath = useRef("/");
  const active = enabled && (onPage || drawerOpen);
  const worlds = useQuery({ queryKey: qk.worlds(), queryFn: () => client.GET<WorldSummary[]>("/worlds"), enabled: active });
  const pageParams = new URLSearchParams(location.search);
  const explicitTarget = pageParams.has("world") || pageParams.has("session");
  const target = onPage ? explicitTarget ? targetFromSearch(location.search, storedTarget.worldId || worlds.data?.at(0)?.id) : storedTarget.worldId ? storedTarget : targetFromSearch(location.search, worlds.data?.at(0)?.id) : storedTarget;
  // Retain the URL-selected conversation before this page is left; no request is triggered here.
  if (onPage && !sameConversation(target, storedTarget)) setStoredTarget(target);
  const key = conversationKey(target);
  const draft = drafts[key] ?? emptyConversationDraft;
  const sessions = useAuthoringSessions(target.worldId, active);
  const detail = useAuthoringSession(target.sessionId, active);
  const sessionMismatch = Boolean(target.sessionId && detail.isSuccess && !belongsToWorld(detail.data.session, target.worldId));
  const currentWorld = worldMatch?.params.worldId ?? channels.data?.world_id;
  const view = useRef({ onPage, target, location });
  useEffect(() => { view.current = { onPage, target, location }; }, [onPage, target, location]);
  useEffect(() => () => { streamController.current?.abort(); }, []);
  useEffect(() => {
    if (onPage && target.worldId && !new URLSearchParams(location.search).has("world")) void navigate(assistantUrl(target), { replace: true });
  }, [onPage, target, location.search, navigate]);

  const send = useAction(async (request: SendRequest): Promise<AuthoringReply> => {
    let nextTarget = request.target;
    let initialDetail: AuthoringDetail;
    if (nextTarget.sessionId) {
      initialDetail = await client.GET<AuthoringDetail>(`/authoring/sessions/${nextTarget.sessionId}`);
      if (!belongsToWorld(initialDetail.session, nextTarget.worldId)) throw new ApiError({ code: "E_VALIDATION", status: 400, detail: "所选会话不属于当前世界" });
    } else {
      const session = await client.POST<AuthoringSession>(`/worlds/${nextTarget.worldId}/authoring/sessions`, { body: { title: request.draft.content.trim().slice(0, 60), loop: request.draft.loop } });
      initialDetail = { session, messages: [], proposals: [] };
      nextTarget = { ...nextTarget, sessionId: session.id };
      setRequestTarget(nextTarget);
      setDrafts((previous) => moveConversationDraft(previous, request.target, nextTarget));
      setStoredTarget((previous) => sameConversation(previous, request.target) ? nextTarget : previous);
      if (view.current.onPage && sameConversation(view.current.target, request.target)) void navigate(assistantUrl(nextTarget), { replace: true });
      await qc.invalidateQueries({ queryKey: authoringKeys.sessions(nextTarget.worldId) });
    }
    const sessionId = initialDetail.session.id;
    qc.setQueryData(authoringKeys.session(sessionId), initialDetail);
    const value = request.draft;
    const controller = new AbortController();
    streamController.current = controller;
    try {
      return await streamAuthoringMessage(client, sessionId, {
        content: value.content.trim(), mode: value.mode, selected_text: value.selectedText ?? "", entity_id: value.entityId, context_entity_id: value.contextEntityId, web_search: value.webSearch, search_query: value.webSearch ? value.searchQuery.trim() : "",
      }, (event) => {
        setStreaming((previous) => event.type === "answer" ? { ...previous, content: event.content } : { ...previous, status: event.message });
      }, { signal: controller.signal });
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
    invalidate: (result) => [authoringKeys.sessions(result.session.world_id), authoringKeys.proposals(result.session.world_id)],
    onSuccess: async (result, request) => {
      setStreaming((previous) => ({ ...previous, completedMessageId: result.message.id }));
      await cacheCompletedConversation(qc, authoringKeys.session(result.session.id), result, request.draft.content);
      const completedKey = conversationKey({ worldId: result.session.world_id, sessionId: result.session.id });
      setDrafts((previous) => ({ ...previous, [completedKey]: { ...clearSourceContext(previous[completedKey] ?? emptyConversationDraft), content: "" } }));
      requestLock.current = false;
    },
    onError: () => { requestLock.current = false; void qc.invalidateQueries({ queryKey: ["authoring-session"] }); return true; },
  });
  const updateDraft = (patch: Partial<ConversationDraft>) => { setDrafts((previous) => ({ ...previous, [key]: { ...(previous[key] ?? emptyConversationDraft), ...patch } })); };
  const moveTo = (next: ConversationTarget) => {
    if (send.isPending) return;
    if (target.worldId !== next.worldId) setDrafts((previous) => ({ ...previous, [key]: clearSourceContext(previous[key] ?? emptyConversationDraft), [conversationKey(next)]: clearSourceContext(previous[conversationKey(next)] ?? emptyConversationDraft) }));
    setStoredTarget(next);
    if (onPage) void navigate(assistantUrl(next));
  };
  const showPage = useCallback(() => {
    setStoredTarget(target);
    setDrawerOpen(false);
    if (!onPage) returnPath.current = `${location.pathname}${location.search}`;
    void navigate(assistantUrl(target));
  }, [target, onPage, location.pathname, location.search, navigate]);
  const showDrawer = () => {
    setStoredTarget(target);
    setDrawerOpen(true);
    if (onPage) void navigate(returnPath.current === "/assistant" || returnPath.current.startsWith("/assistant?") ? target.worldId ? `/worlds/${target.worldId}?tab=build` : "/" : returnPath.current);
  };
  const openAssistant = useCallback((launch: AuthoringLaunch = {}) => {
    if (!enabled) return;
    const busyTarget = send.isPending ? requestTarget : null;
    const worldId = launch.worldId ?? currentWorld ?? (target.worldId || (worlds.data?.at(0)?.id ?? ""));
    const previous = target.worldId === worldId ? target : storedTarget.worldId === worldId ? storedTarget : { worldId };
    const next = busyTarget ?? { worldId, sessionId: launch.sessionId ?? previous.sessionId };
    if (!busyTarget) setDrafts((all) => {
      const nextKey = conversationKey(next);
      const old = all[nextKey] ?? emptyConversationDraft;
      return { ...all, [nextKey]: draftForLaunch(target.worldId === next.worldId ? old : clearSourceContext(old), launch) };
    });
    setStoredTarget(next);
    if (launch.surface === "drawer" && !onPage) setDrawerOpen(true);
    else {
      setDrawerOpen(false);
      if (!onPage) returnPath.current = `${location.pathname}${location.search}`;
      void navigate(assistantUrl(next));
    }
  }, [enabled, send.isPending, requestTarget, currentWorld, target, worlds.data, storedTarget, onPage, location.pathname, location.search, navigate]);
  useEffect(() => {
    if (!enabled) return;
    const shortcut = (event: KeyboardEvent) => { if ((event.metaKey || event.ctrlKey) && event.shiftKey && event.key.toLowerCase() === "k") { event.preventDefault(); if (drawerOpen) showPage(); else openAssistant(); } };
    window.addEventListener("keydown", shortcut);
    return () => { window.removeEventListener("keydown", shortcut); };
  }, [enabled, drawerOpen, showPage, openAssistant]);
  const validWorld = Boolean(worlds.data?.some((world) => world.id === target.worldId));
  const validSession = !target.sessionId || (detail.isSuccess && belongsToWorld(detail.data.session, target.worldId));
  const canSend = enabled && validWorld && validSession && !send.isPending && Boolean(draft.content.trim()) && (!draft.webSearch || Boolean(draft.searchQuery.trim()));
  const requestHere = Boolean(requestTarget && sameConversation(requestTarget, target));
  const completedHere = Boolean(streaming.completedMessageId && detail.data?.messages.some((message) => message.id === streaming.completedMessageId));
  const sendingHere = requestHere && send.isPending && !completedHere;
  const workspace: AuthoringWorkspace = {
    enabled, target, worlds, sessions, detail, draft, updateDraft, busy: send.isPending, sendingHere, sentContent: send.variables?.draft.content.trim() ?? "", pendingUserVisible: requestHere && (send.isPending || send.isError) && !completedHere, streamingContent: requestHere ? streaming.content : "", streamingStatus: requestHere ? streaming.status : "", sendError: requestHere ? send.error : null, canSend, sessionMismatch,
    submit: () => { if (!canSend || requestLock.current) return; requestLock.current = true; setRequestTarget(target); setStreaming({ content: "", status: target.sessionId ? "正在连接创作助手…" : "正在创建会话…" }); send.mutate({ target, draft }); },
    changeWorld: (worldId) => { moveTo({ worldId }); },
    changeSession: (sessionId) => { moveTo({ worldId: target.worldId, sessionId: sessionId || undefined }); },
    newConversation: () => { if (send.isPending) return; const next = { worldId: target.worldId }; setDrafts((previous) => ({ ...previous, [conversationKey(next)]: emptyConversationDraft })); moveTo(next); },
    showPage, showDrawer,
  };
  return <AuthoringContext value={openAssistant}><AuthoringDismissContext value={() => { setDrawerOpen(false); }}><AuthoringWorkspaceContext value={workspace}>{children}{enabled ? <>
    <Drawer open={drawerOpen && !onPage} onClose={() => { setDrawerOpen(false); }} title="创作助手">
      <div className="authoring-drawer-workspace"><div className="authoring-drawer-context"><AuthoringWorldSelect /><AuthoringSessionSelect /></div><div className="authoring-drawer-toolbar"><AuthoringEngine /><Button aria-label="打开完整对话页" title="打开完整对话页" onClick={showPage}><span>打开完整对话页</span><Icon name="external" size={16} /></Button></div><AuthoringConversation withEngine={false} /></div>
    </Drawer>
  </> : null}</AuthoringWorkspaceContext></AuthoringDismissContext></AuthoringContext>;
}
