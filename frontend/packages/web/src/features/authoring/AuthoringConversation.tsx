import { Banner, Button, Collapsible, Field, Select, TextArea } from "@fireside/ui";
import { useEffect, useRef } from "react";
import { Link } from "react-router";
import { errorText } from "../../shared/i18n/errors";
import { Icon } from "../../shared/ui/Icon";
import { QueryState } from "../../shared/ui/QueryState";
import { useAuthoringDismiss, useAuthoringWorkspace } from "./context";
import { AuthoringSources, ProposalReview } from "./ProposalReview";
import { WebResearchField } from "./WebResearchField";

export function AuthoringWorldSelect() {
  const workspace = useAuthoringWorkspace();
  const dismiss = useAuthoringDismiss();
  return <div className="authoring-world-select"><Field label="工作世界"><Select value={workspace.target.worldId} disabled={workspace.busy} placeholder="选择世界" options={(workspace.worlds.data ?? []).map((world) => ({ value: world.id, label: world.name }))} onChange={workspace.changeWorld} /></Field>{workspace.target.worldId ? <Link to={`/worlds/${workspace.target.worldId}?tab=build`} onClick={dismiss}>打开世界 Wiki</Link> : null}{workspace.worlds.isError ? <Banner tone="danger">{errorText(workspace.worlds.error)}<Button onClick={() => { void workspace.worlds.refetch(); }}>重试</Button></Banner> : null}</div>;
}

export function AuthoringSessionSelect() {
  const workspace = useAuthoringWorkspace();
  const loading = Boolean(workspace.target.worldId) && workspace.sessions.isPending;
  return <div className="authoring-session-bar"><Select aria-label="历史会话" value={workspace.target.sessionId ?? ""} placeholder={loading ? "正在读取会话…" : "新会话"} options={(workspace.sessions.data ?? []).map((session) => ({ value: session.id, label: session.title }))} disabled={workspace.busy || loading || !workspace.target.worldId} onChange={workspace.changeSession} /><Button disabled={workspace.busy || !workspace.target.worldId} onClick={workspace.newConversation}>新会话</Button>{workspace.sessions.isError ? <p className="authoring-session-error" role="alert">{errorText(workspace.sessions.error)}<Button loading={workspace.sessions.isFetching} onClick={() => { void workspace.sessions.refetch(); }}>重试</Button></p> : null}</div>;
}

export function AuthoringSessionList() {
  const workspace = useAuthoringWorkspace();
  return <div className="authoring-session-list"><div className="authoring-session-list-heading"><h2>会话</h2><Button disabled={workspace.busy || !workspace.target.worldId} onClick={workspace.newConversation}><Icon name="plus" size={15} />新会话</Button></div>{workspace.target.worldId ? <QueryState q={workspace.sessions} loading="正在读取会话…">{(sessions) => sessions.length ? <nav aria-label="创作助手历史会话">{sessions.map((session) => <Button key={session.id} aria-current={session.id === workspace.target.sessionId ? "page" : undefined} disabled={workspace.busy} onClick={() => { workspace.changeSession(session.id); }}><span>{session.title}</span><time dateTime={session.updated_at}>{new Date(session.updated_at).toLocaleDateString()}</time></Button>)}</nav> : <p className="authoring-hint">暂无会话</p>}</QueryState> : null}</div>;
}

/** Both surfaces render this view; all editable state and requests live in the provider. */
export function AuthoringConversation() {
  const workspace = useAuthoringWorkspace();
  const { target, detail, draft } = workspace;
  const messages = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (messages.current) messages.current.scrollTop = messages.current.scrollHeight;
  }, [target.sessionId, detail.data?.messages.length, workspace.sendingHere]);
  const knownWorld = workspace.worlds.data?.some((world) => world.id === target.worldId);
  return <div className="authoring-conversation">
    <div ref={messages} className="authoring-messages" role="log" aria-label="创作助手会话" aria-live="polite" aria-busy={workspace.sendingHere}>
      {!target.worldId ? <p className="authoring-hint">先选择或<Link to="/?view=worlds">创建世界</Link>，再开始对话。</p> : workspace.worlds.isSuccess && !knownWorld ? <Banner tone="danger">找不到这个世界，请重新选择。</Banner> : workspace.sessionMismatch ? <Banner tone="danger">这段会话不属于当前世界。请选择该世界的会话或新建会话。</Banner> : target.sessionId ? <QueryState q={detail} loading="正在读取会话…">{(data) => data.messages.map((message) => {
        const proposal = data.proposals.find((item) => item.id === message.proposal_id);
        return <article className={`authoring-message is-${message.role}`} key={message.id}><div className="authoring-message-role">{message.role === "user" ? "你" : "创作助手"}</div>{message.content.trim() !== proposal?.summary.trim() ? <p className="authoring-preserve-lines">{message.content}</p> : null}{proposal ? <ProposalReview key={proposal.id} proposal={proposal} compact /> : <AuthoringSources citations={message.citations} worldId={target.worldId} />}</article>;
      })}</QueryState> : <div className="authoring-chat-empty"><h2>{draft.mode === "ask" ? "查询世界资料" : "起草或修改设定"}</h2><p>{draft.mode === "ask" ? "输入要查找的人物、地点或设定。" : "描述需要创建或修改的内容。提案经采纳后写入世界 Wiki。"}</p></div>}
      {workspace.sendingHere ? <div className="authoring-pending" role="status">{workspace.sentContent ? <p>{workspace.sentContent}</p> : null}<span className="live-dot" />正在查阅资料并生成回复…</div> : null}
    </div>
    <form className="authoring-composer" onSubmit={(event) => { event.preventDefault(); workspace.submit(); }}>
      <div className="authoring-composer-fields">
        {draft.selectedText ? <div className="authoring-selection-context"><span>所选文字：{draft.selectedText}</span><Button aria-label="移除选中文字" disabled={workspace.busy} onClick={() => { workspace.updateDraft({ selectedText: undefined }); }}><Icon name="close" size={16} /></Button></div> : null}
        {draft.entityId || draft.contextEntityId ? <small className="authoring-hint">{draft.entityId ? "本次完善当前词条。" : "已附带来源词条，所选文字将用于创建新词条。"}</small> : null}
        <div className="authoring-composer-options"><div className="authoring-mode"><Button aria-pressed={draft.mode === "edit"} disabled={workspace.busy} onClick={() => { workspace.updateDraft({ mode: "edit" }); }}>创作与修改</Button><Button aria-pressed={draft.mode === "ask"} disabled={workspace.busy} onClick={() => { workspace.updateDraft({ mode: "ask" }); }}>只查询资料</Button></div><Collapsible summary={draft.webSearch ? "联网补充 · 已开启" : "联网补充"}><WebResearchField value={draft.webSearch} onChange={(webSearch) => { workspace.updateDraft({ webSearch }); }} query={draft.searchQuery} onQueryChange={(searchQuery) => { workspace.updateDraft({ searchQuery }); }} disabled={workspace.busy} /></Collapsible></div>
        <TextArea aria-label="向创作助手提问" value={draft.content} onChange={(content) => { workspace.updateDraft({ content }); }} rows={3} maxLength={12000} disabled={workspace.busy || !target.worldId || workspace.sessionMismatch} placeholder={draft.mode === "ask" ? "查询人物、地点、规则或设定的来源…" : "描述要新建、补充或修改的内容…"} onKeyDown={(event) => { if ((event.metaKey || event.ctrlKey) && event.key === "Enter") { event.preventDefault(); workspace.submit(); } }} />
        {workspace.sendError ? <Banner tone="danger">{errorText(workspace.sendError)}</Banner> : null}
      </div>
      <div className="authoring-composer-footer"><small>{workspace.busy ? "生成期间可切换对话页面与侧栏查看进度" : "⌘ / Ctrl + Enter 发送"}</small><Button type="submit" className="button-primary" loading={workspace.sendingHere} disabled={!workspace.canSend}>{workspace.sendError ? "重试" : "发送"}<Icon name="arrow" size={15} /></Button></div>
    </form>
  </div>;
}
