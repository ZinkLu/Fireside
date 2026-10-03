import type { ChannelSummary } from "@fireside/api-client";
import { Banner, Button, Drawer, Field, Select, TextArea } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Link, useMatch } from "react-router";
import { useWorlds } from "../../entities/world";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { Icon } from "../../shared/ui/Icon";
import { QueryState } from "../../shared/ui/QueryState";
import { authoringKeys, useAuthoringClient, useAuthoringSession, useAuthoringSessions } from "./api";
import { AuthoringContext, AuthoringDismissContext } from "./context";
import { AuthoringSources, ProposalReview } from "./ProposalReview";
import type { AuthoringLaunch, AuthoringMessage, AuthoringProposal, AuthoringSession } from "./types";
import { WebResearchField } from "./WebResearchField";
import "./authoring.css";

function Conversation({ worldId, launch, active, onBusy, onClose, worldSelector }: { worldId: string; launch: AuthoringLaunch; active: boolean; onBusy: (busy: boolean) => void; onClose: () => void; worldSelector: ReactNode }) {
  const client = useAuthoringClient();
  const qc = useQueryClient();
  const sessions = useAuthoringSessions(worldId, active);
  const [chosenSession, setChosenSession] = useState<string | null>(null);
  const sessionId = chosenSession ?? sessions.data?.at(0)?.id;
  const detail = useAuthoringSession(sessionId, active);
  const [draft, setDraft] = useState(launch.prompt ?? "");
  const [mode, setMode] = useState<"ask" | "edit">(launch.mode ?? "edit");
  const [selection, setSelection] = useState(launch.selectedText);
  const [entityId, setEntityId] = useState(launch.entityId);
  const [contextEntityId, setContextEntityId] = useState(launch.contextEntityId);
  const [webSearch, setWebSearch] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [inFlight, setInFlight] = useState("");
  const send = useAction(async () => {
    let id = sessionId;
    if (!id) {
      const session = await client.POST<AuthoringSession>(`/worlds/${worldId}/authoring/sessions`, { body: { title: draft.trim().slice(0, 60) } });
      id = session.id;
      setChosenSession(id);
      await qc.invalidateQueries({ queryKey: authoringKeys.sessions(worldId) });
    }
    setInFlight(draft.trim());
    return client.POST<{ session: AuthoringSession; message: AuthoringMessage; proposal: AuthoringProposal | null }>(`/authoring/sessions/${id}/messages`, { body: { content: draft.trim(), mode, selected_text: selection, entity_id: entityId, context_entity_id: contextEntityId, web_search: webSearch, ...(webSearch ? { search_query: searchQuery.trim() } : {}) } });
  }, {
    invalidate: [["authoring-session"], authoringKeys.sessions(worldId), authoringKeys.proposals(worldId)],
    onSuccess: () => { setDraft(""); setInFlight(""); setSelection(undefined); setEntityId(undefined); setContextEntityId(undefined); },
    onError: () => { setInFlight(""); void qc.invalidateQueries({ queryKey: ["authoring-session"] }); return true; },
  });
  useEffect(() => { onBusy(send.isPending); return () => { onBusy(false); }; }, [send.isPending, onBusy]);
  const submit = () => { if (draft.trim() && (!webSearch || searchQuery.trim()) && !send.isPending) send.mutate(); };
  return <Drawer open={active} onClose={onClose} title={<span className="authoring-title"><Icon name="spark" />创作助手</span>}>{worldSelector}<div className="authoring-conversation">
    <div className="authoring-session-bar"><Select aria-label="历史会话" value={sessionId ?? ""} placeholder="新会话" options={(sessions.data ?? []).map((session) => ({ value: session.id, label: session.title }))} disabled={send.isPending} onChange={(id) => { setChosenSession(id); setInFlight(""); send.reset(); }} /><Button disabled={send.isPending} onClick={() => { setChosenSession(""); setDraft(""); setSelection(undefined); setEntityId(undefined); setContextEntityId(undefined); send.reset(); }}>新会话</Button></div>
    {sessions.isError ? <Banner tone="danger">{errorText(sessions.error)}<Button onClick={() => { void sessions.refetch(); }}>重试</Button></Banner> : null}
    <div className="authoring-messages" aria-label="创作助手会话" aria-busy={send.isPending}>
      {sessionId ? <QueryState q={detail} loading="正在读取会话…">{(data) => data.messages.map((message) => {
        const proposal = data.proposals.find((item) => item.id === message.proposal_id);
        return <article className={`authoring-message is-${message.role}`} key={message.id}><div className="authoring-message-role">{message.role === "user" ? "你" : "创作助手"}</div>{message.content.trim() !== proposal?.summary.trim() ? <p className="authoring-preserve-lines">{message.content}</p> : null}{proposal ? <ProposalReview key={proposal.id} proposal={proposal} compact /> : <AuthoringSources citations={message.citations} worldId={worldId} />}</article>;
      })}</QueryState> : <p className="authoring-hint">可查询人物、设定与来源，或生成世界 Wiki 的修改提案。所有修改都需审阅后采纳。</p>}
      {send.isPending ? <div className="authoring-pending" role="status">{inFlight ? <p>{inFlight}</p> : null}<span className="live-dot" />正在查阅资料并生成回复…</div> : null}
    </div>
    <form className="authoring-composer" onSubmit={(event) => { event.preventDefault(); submit(); }}>
      {selection ? <div className="authoring-selection-context"><span>所选文字：{selection}</span><Button aria-label="移除选中文字" disabled={send.isPending} onClick={() => { setSelection(undefined); }}>×</Button></div> : null}
      {entityId || contextEntityId ? <small className="authoring-hint">{entityId ? "本次完善当前词条。" : "已附带来源词条，所选文字将用于创建新词条。"}</small> : null}
      <div className="authoring-mode"><Button aria-pressed={mode === "edit"} disabled={send.isPending} onClick={() => { setMode("edit"); }}>创作与修改</Button><Button aria-pressed={mode === "ask"} disabled={send.isPending} onClick={() => { setMode("ask"); }}>只查询资料</Button></div>
      <TextArea aria-label="向创作助手提问" value={draft} onChange={setDraft} rows={4} maxLength={12000} disabled={send.isPending} placeholder={mode === "ask" ? "查询人物、地点、规则或设定的来源…" : "描述要新建、补充或修改的内容…"} onKeyDown={(event) => { if ((event.metaKey || event.ctrlKey) && event.key === "Enter") { event.preventDefault(); submit(); } }} />
      <WebResearchField value={webSearch} onChange={setWebSearch} query={searchQuery} onQueryChange={setSearchQuery} disabled={send.isPending} />
      {send.error ? <Banner tone="danger">{errorText(send.error)}</Banner> : null}
      <div className="authoring-composer-footer"><small>⌘ / Ctrl + Enter 发送</small><Button type="submit" className="button-primary" loading={send.isPending} disabled={!draft.trim() || (webSearch && !searchQuery.trim())}>{send.error ? "重试" : "发送"}<Icon name="arrow" size={15} /></Button></div>
    </form>
  </div></Drawer>;
}

function Assistant({ launch, open, onClose, onWorldChange, busy, setBusy }: { launch: AuthoringLaunch; open: boolean; onClose: () => void; onWorldChange: (id: string) => void; busy: boolean; setBusy: (busy: boolean) => void }) {
  const worlds = useWorlds();
  const worldId = launch.worldId ?? worlds.data?.at(0)?.id ?? "";
  const worldSelector = <>
    <div className="authoring-world-select"><Field label="工作世界"><Select value={worldId} disabled={busy} placeholder="选择世界" options={(worlds.data ?? []).map((world) => ({ value: world.id, label: world.name }))} onChange={onWorldChange} /></Field>{worldId ? <Link to={`/worlds/${worldId}?tab=build`} onClick={onClose}>打开构建模式 ↗</Link> : null}</div>
    {worlds.isError ? <Banner tone="danger">{errorText(worlds.error)}<Button onClick={() => { void worlds.refetch(); }}>重试</Button></Banner> : null}
  </>;
  return worldId ? <Conversation key={worldId} worldId={worldId} launch={launch} active={open} onBusy={setBusy} onClose={onClose} worldSelector={worldSelector} /> : <Drawer open={open} onClose={onClose} title="创作助手">{worldSelector}<p className="authoring-hint">先在书房新建世界，再查询或构建基础 Wiki。</p></Drawer>;
}

export function AuthoringProvider({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const worldMatch = useMatch("/worlds/:worldId/*");
  const channelMatch = useMatch("/channels/:channelId/*");
  const client = useAuthoringClient();
  const channels = useQuery({ queryKey: ["authoring-current-channel", channelMatch?.params.channelId], queryFn: () => client.GET<ChannelSummary>(`/channels/${String(channelMatch?.params.channelId)}`), enabled: enabled && Boolean(channelMatch?.params.channelId) });
  const currentWorld = worldMatch?.params.worldId ?? channels.data?.world_id;
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [launch, setLaunch] = useState<AuthoringLaunch>({});
  const [version, setVersion] = useState(0);
  const openAssistant = useCallback((next?: AuthoringLaunch) => {
    if (!enabled) return;
    if (busy) { setOpen(true); return; }
    if (next !== undefined || (!launch.worldId && currentWorld)) {
      setLaunch((previous) => ({ ...next, worldId: next?.worldId ?? currentWorld ?? previous.worldId }));
      setVersion((value) => value + 1);
    }
    setOpen(true);
  }, [enabled, busy, currentWorld, launch.worldId]);
  useEffect(() => {
    if (!enabled) return;
    const shortcut = (event: KeyboardEvent) => { if ((event.metaKey || event.ctrlKey) && event.shiftKey && event.key.toLowerCase() === "k") { event.preventDefault(); if (open) setOpen(false); else openAssistant(); } };
    window.addEventListener("keydown", shortcut);
    return () => { window.removeEventListener("keydown", shortcut); };
  }, [enabled, open, openAssistant]);
  return <AuthoringContext value={openAssistant}><AuthoringDismissContext value={() => { setOpen(false); }}>{children}{enabled ? <>
    <Button className="authoring-launcher" onClick={() => { if (open) setOpen(false); else openAssistant(); }} aria-label="打开创作助手" title="创作助手 · ⌘ / Ctrl + Shift + K" aria-haspopup="dialog"><Icon name="spark" size={20} /><span>创作助手</span></Button>
    <Assistant key={version} launch={launch} open={open} onClose={() => { setOpen(false); }} onWorldChange={(id) => { setLaunch({ worldId: id }); setVersion((value) => value + 1); }} busy={busy} setBusy={setBusy} />
  </> : null}</AuthoringDismissContext></AuthoringContext>;
}
