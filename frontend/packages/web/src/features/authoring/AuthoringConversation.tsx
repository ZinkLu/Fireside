import { Banner, Button, Field, Select, TextArea, useStreamingReveal } from "@fireside/ui";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import { type AgentLoopName } from "@fireside/api-client";
import { useAgentLoops, useAgentTemplates } from "../../entities/agents";
import { useModelDefaults } from "../../entities/settings";
import { GLOBAL_SETTINGS_SECTIONS, globalSettingsPath } from "../../shared/modules";
import { AgentEngineBadge } from "../../shared/ui/AgentEngineBadge";
import { errorText } from "../../shared/i18n/errors";
import { Icon } from "../../shared/ui/Icon";
import { QueryState } from "../../shared/ui/QueryState";
import { useAuthoringDismiss, useAuthoringWorkspace } from "./context";
import { AuthoringSources, ProposalReview } from "./ProposalReview";
import { WebResearchField } from "./WebResearchField";
import { AuthoringContent } from "./AuthoringContent";

export function AuthoringWorldSelect() {
  const workspace = useAuthoringWorkspace();
  const dismiss = useAuthoringDismiss();
  return <div className="authoring-world-select"><Field label="工作世界"><Select value={workspace.target.worldId} disabled={workspace.busy} placeholder="选择世界" options={(workspace.worlds.data ?? []).map((world) => ({ value: world.id, label: world.name }))} onChange={workspace.changeWorld} /></Field>{workspace.target.worldId ? <Link to={`/worlds/${workspace.target.worldId}?tab=build`} onClick={dismiss}>打开世界</Link> : null}{workspace.worlds.isError ? <Banner tone="danger">{errorText(workspace.worlds.error)}<Button onClick={() => { void workspace.worlds.refetch(); }}>重试</Button></Banner> : null}</div>;
}

export function AuthoringSessionSelect() {
  const workspace = useAuthoringWorkspace();
  const loading = Boolean(workspace.target.worldId) && workspace.sessions.isPending;
  return <div className="authoring-session-bar"><Select aria-label="历史会话" value={workspace.target.sessionId ?? ""} placeholder={loading ? "正在读取会话…" : "新会话"} options={(workspace.sessions.data ?? []).map((session) => ({ value: session.id, label: session.title }))} disabled={workspace.busy || loading || !workspace.target.worldId} onChange={workspace.changeSession} /><Button disabled={workspace.busy || !workspace.target.worldId} onClick={workspace.newConversation}>新会话</Button>{workspace.sessions.isError ? <p className="authoring-session-error" role="alert">{errorText(workspace.sessions.error)}<Button loading={workspace.sessions.isFetching} onClick={() => { void workspace.sessions.refetch(); }}>重试</Button></p> : null}</div>;
}

export function AuthoringSessionList() {
  const workspace = useAuthoringWorkspace();
  return <div className="authoring-session-list"><div className="authoring-session-list-heading"><h2>会话</h2><Button className="button-ghost" disabled={workspace.busy || !workspace.target.worldId} onClick={workspace.newConversation}><Icon name="plus" size={15} />新会话</Button></div>{workspace.target.worldId ? <QueryState q={workspace.sessions} loading="正在读取会话…">{(sessions) => sessions.length ? <nav aria-label="创作助手历史会话">{sessions.map((session) => <Button key={session.id} title={session.title} aria-current={session.id === workspace.target.sessionId ? "page" : undefined} disabled={workspace.busy} onClick={() => { workspace.changeSession(session.id); }}><span className="authoring-session-title">{session.title}</span><span className="authoring-session-meta"><AgentEngineBadge loop={session.loop} /><time dateTime={session.updated_at}>{new Date(session.updated_at).toLocaleDateString("zh-CN", { month: "numeric", day: "numeric" })}</time></span></Button>)}</nav> : <p className="authoring-hint">暂无会话</p>}</QueryState> : null}</div>;
}

export function AuthoringEngine() {
  const workspace = useAuthoringWorkspace();
  const [expanded, setExpanded] = useState(false);
  const detailsId = useId();
  const loops = useAgentLoops();
  const templates = useAgentTemplates();
  const defaults = useModelDefaults();
  const session = workspace.detail.data?.session;
  const currentSession = workspace.target.sessionId && session?.id === workspace.target.sessionId && session.world_id === workspace.target.worldId ? session : undefined;
  const defaultLoop = templates.data?.find((template) => template.role === "authoring_assistant")?.loop ?? loops.data?.find((loop) => loop.active)?.name ?? "pydantic_ai";
  const name = currentSession?.loop ?? workspace.draft.loop ?? defaultLoop;
  const engine = loops.data?.find((loop) => loop.name === name);
  const templateModel = templates.data?.find((template) => template.role === "authoring_assistant")?.model;
  const model = currentSession ? currentSession.model : name === defaultLoop ? templateModel : undefined;
  const forcedTest = defaults.data?.forced === "test" || defaults.data?.forced?.startsWith("test:");
  const effectiveModel = forcedTest ? defaults.data?.forced : model ?? defaults.data?.forced ?? defaults.data?.effective.default;
  const offline = name === "pydantic_ai" && (effectiveModel === "test" || effectiveModel?.startsWith("test:"));
  if (workspace.target.sessionId && !currentSession) return <div className="authoring-engine"><small>正在读取会话引擎…</small></div>;
  return <div className="authoring-engine">
    <div className="authoring-engine-choice">
      {!workspace.target.sessionId ? <Select<AgentLoopName | ""> aria-label="新会话运行引擎" value={workspace.draft.loop ?? ""} placeholder={`默认 · ${loops.data?.find((loop) => loop.name === defaultLoop)?.title ?? "Pydantic AI"}`} options={(loops.data ?? []).map((loop) => ({ value: loop.name, label: `${loop.title}${!loop.available ? " · 未安装" : loop.ready === false ? " · 未就绪" : ""}`, disabled: !loop.available || loop.ready === false }))} disabled={workspace.busy || loops.isPending} onChange={(loop) => { workspace.updateDraft({ loop: loop || undefined }); }} /> : null}
      <Button className="authoring-engine-details-toggle button-ghost" aria-label="引擎详情" aria-expanded={expanded} aria-controls={detailsId} onClick={() => { setExpanded(!expanded); }}>{workspace.target.sessionId ? <AgentEngineBadge loop={name} /> : "引擎详情"}<Icon name="chevron" size={14} /></Button>
    </div>
    <div className="authoring-engine-details" id={detailsId} hidden={!expanded}>{currentSession ? <small>本会话固定使用此引擎 · 新会话可更换</small> : null}<small>{name === "pydantic_ai" ? "使用设置中的文本服务与 API 密钥。" : name === "claude_sdk" || name === "codex" ? "使用本机登录与该引擎的设置。" : engine?.description} <Link to={globalSettingsPath("agents")}>查看引擎设置</Link></small></div>
    {offline ? <Banner tone="warning">当前为离线测试模式，只返回固定示例，不能正常对话。{forcedTest ? "请移除启动时的测试模式配置并重启服务，或在新会话中选择已登录的 Claude / Codex。" : <>请在<Link to={globalSettingsPath("models")}>{GLOBAL_SETTINGS_SECTIONS.models.label}</Link>和<Link to={globalSettingsPath("agents")}>{GLOBAL_SETTINGS_SECTIONS.agents.label}</Link>设置中选择真实服务。</>}</Banner> : null}
    {engine?.ready === false || engine?.available === false ? <Banner tone="warning">{engine.detail}</Banner> : null}
    {loops.isError ? <Banner tone="danger">{errorText(loops.error)}<Button onClick={() => { void loops.refetch(); }}>重新检查</Button></Banner> : null}
  </div>;
}

/** 回复正文边写边显示：按到达的累计正文逐字铺开（与稿纸同一节奏），每长一点就通知外层跟随滚动。 */
function StreamingReply({ content, onGrow }: { content: string; onGrow: () => void }) {
  const { shown } = useStreamingReveal(content);
  const grow = useRef(onGrow);
  useEffect(() => { grow.current = onGrow; });
  useEffect(() => { grow.current(); }, [shown]);
  return <AuthoringContent content={content.slice(0, shown)} />;
}

/** Both surfaces render this view; all editable state and requests live in the provider. */
export function AuthoringConversation({ withEngine = true }: { withEngine?: boolean }) {
  const workspace = useAuthoringWorkspace();
  const { target, detail, draft } = workspace;
  const messages = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(true);
  const autoTop = useRef<number | null>(null);
  const [showLatest, setShowLatest] = useState(false);
  /** 回复逐字铺开时跟到最底；位置比上次自动滚到的地方靠上，说明用户往上翻了，就停下（不等滚动事件）。 */
  const followReply = () => {
    const node = messages.current;
    if (!node || !stickToBottom.current) return;
    if (autoTop.current !== null && node.scrollTop < autoTop.current - 2) {
      stickToBottom.current = false;
      setShowLatest(true);
      return;
    }
    node.scrollTop = node.scrollHeight;
    autoTop.current = node.scrollTop;
  };
  useEffect(() => {
    stickToBottom.current = true;
  }, [target.sessionId]);
  useEffect(() => {
    if (workspace.sendingHere) stickToBottom.current = true;
  }, [workspace.sendingHere]);
  useEffect(() => {
    if (messages.current && stickToBottom.current) messages.current.scrollTop = messages.current.scrollHeight;
  }, [target.sessionId, detail.data?.messages.length, workspace.sendingHere, workspace.streamingContent, workspace.streamingStatus]);
  const world = workspace.worlds.data?.find((item) => item.id === target.worldId);
  const knownWorld = Boolean(world);
  const starters = draft.mode === "ask" ? [
    { label: "梳理人物关系", content: "请梳理当前世界的主要人物与关系，并标注资料来源。" },
    { label: "检查剧本问题", content: "请查阅当前世界的剧本，检查设定矛盾与人物动机，并给出具体依据。" },
  ] : [
    { label: "起草一个人物", content: "请结合当前世界的设定，起草一个新人物，包括人物简介、动机和说话方式，生成可审阅的提案。" },
    { label: "补充世界设定", content: "请先查阅当前世界的资料，找出一处值得补充的设定，并生成可审阅的提案。" },
  ];
  return <div className="authoring-conversation">
    {withEngine ? <AuthoringEngine /> : null}
    <div ref={messages} className="authoring-messages" role="log" aria-label="创作助手会话" aria-live="polite" aria-busy={workspace.sendingHere} onScroll={() => { const node = messages.current; if (node) { stickToBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 60; setShowLatest(!stickToBottom.current); } }}>
      {!target.worldId ? <p className="authoring-hint">先选择或<Link to="/?view=worlds">创建世界</Link>，再开始对话。</p> : workspace.worlds.isSuccess && !knownWorld ? <Banner tone="danger">找不到这个世界，请重新选择。</Banner> : workspace.sessionMismatch ? <Banner tone="danger">这段会话不属于当前世界。请选择该世界的会话或新建会话。</Banner> : target.sessionId ? <QueryState q={detail} loading="正在读取会话…">{(data) => data.messages.map((message) => {
        const proposal = data.proposals.find((item) => item.id === message.proposal_id);
        return <article className={`authoring-message is-${message.role}`} key={message.id}><div className="authoring-message-role">{message.role === "user" ? "你" : "创作助手"}</div>{message.content.trim() !== proposal?.summary.trim() ? message.role === "user" ? <p className="authoring-preserve-lines">{message.content}</p> : <AuthoringContent content={message.content} /> : null}{proposal ? <ProposalReview key={proposal.id} proposal={proposal} compact /> : <AuthoringSources citations={message.citations} worldId={target.worldId} />}</article>;
      })}</QueryState> : <div className="authoring-chat-empty"><h2>{world?.name ?? "开始新会话"}</h2><p>{draft.mode === "ask" ? "查阅人物与设定，或检查剧本中的矛盾。回答会附上可用的资料来源。" : "想补充哪一部分？描述人物、设定或剧情，修改会先生成提案，由你审阅采纳。"}</p><div className="authoring-starters">{starters.map((starter) => <Button key={starter.label} className="button-ghost" disabled={workspace.busy || !knownWorld} onClick={() => { workspace.updateDraft({ content: starter.content }); messages.current?.parentElement?.querySelector<HTMLTextAreaElement>("textarea")?.focus(); }}>{starter.label}</Button>)}</div></div>}
      {workspace.pendingUserVisible ? <article className="authoring-message is-user is-pending"><div className="authoring-message-role">你</div><p className="authoring-preserve-lines">{workspace.sentContent}</p></article> : null}
      {workspace.sendingHere || Boolean(workspace.sendError && workspace.streamingContent) ? <article className="authoring-message is-assistant is-streaming"><div className="authoring-message-role">创作助手</div>{workspace.streamingContent ? <StreamingReply content={workspace.streamingContent} onGrow={followReply} /> : null}<div className={`authoring-stream-status${workspace.sendError ? " is-error" : ""}`} role="status">{workspace.sendingHere ? <span className="authoring-stream-dots" aria-hidden="true"><i /><i /><i /></span> : null}{workspace.sendError ? "回复中断，已收到的内容保留在这里" : workspace.streamingStatus || "正在查阅资料…"}</div></article> : null}
    </div>
    {showLatest ? <div className="authoring-latest-row"><Button className="authoring-latest" onClick={() => { stickToBottom.current = true; if (messages.current) messages.current.scrollTop = messages.current.scrollHeight; setShowLatest(false); }}>查看最新回复<Icon name="arrow" size={13} /></Button></div> : null}
    <form className="authoring-composer" onSubmit={(event) => { event.preventDefault(); workspace.submit(); }}>
      <div className="authoring-composer-fields">
        {draft.selectedText ? <div className="authoring-selection-context"><span>所选文字：{draft.selectedText}</span><Button aria-label="移除选中文字" disabled={workspace.busy} onClick={() => { workspace.updateDraft({ selectedText: undefined }); }}><Icon name="close" size={16} /></Button></div> : null}
        {draft.entityId || draft.contextEntityId ? <small className="authoring-hint">{draft.entityId ? "本次完善当前词条。" : "已附带来源词条，所选文字将用于创建新词条。"}</small> : null}
        {workspace.sendError ? <Banner tone="danger">{errorText(workspace.sendError)}</Banner> : null}
        <div className="authoring-composer-box"><TextArea aria-label="向创作助手提问" value={draft.content} onChange={(content) => { workspace.updateDraft({ content }); }} rows={2} maxLength={12000} disabled={workspace.busy || !target.worldId || workspace.sessionMismatch} placeholder={draft.mode === "ask" ? "查询人物、地点，或检查剧本…" : "描述你想新建、补充或修改的内容…"} onKeyDown={(event) => { if (!event.nativeEvent.isComposing && (event.metaKey || event.ctrlKey) && event.key === "Enter") { event.preventDefault(); workspace.submit(); } }} />
          <div className="authoring-composer-toolbar"><Select<"edit" | "ask"> className="authoring-mode-select" aria-label="工作模式" value={draft.mode} options={[{ value: "edit", label: "创作与修改" }, { value: "ask", label: "只查询资料" }]} disabled={workspace.busy} onChange={(mode) => { workspace.updateDraft({ mode }); }} /><WebResearchField compact value={draft.webSearch} onChange={(webSearch) => { workspace.updateDraft({ webSearch }); }} query={draft.searchQuery} onQueryChange={(searchQuery) => { workspace.updateDraft({ searchQuery }); }} disabled={workspace.busy} /><Button type="submit" className="button-primary authoring-send" aria-label={workspace.sendError ? "重试" : workspace.sendingHere ? "正在生成" : "发送"} disabled={!workspace.canSend}><span>{workspace.sendError ? "重试" : workspace.sendingHere ? "生成中" : "发送"}</span><Icon name="arrow" size={16} /></Button></div>
        </div>
      </div>
      <div className="authoring-composer-footer">{draft.webSearch && !draft.searchQuery.trim() ? <small>填写搜索关键词后即可发送</small> : null}<small className="authoring-shortcut">Ctrl / ⌘ ↵ 发送</small></div>
    </form>
  </div>;
}
