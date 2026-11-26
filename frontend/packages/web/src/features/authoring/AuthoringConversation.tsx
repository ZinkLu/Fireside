import { authoringStarters } from "./model";
import { Banner, Button, Disclosure, Select, TextArea, useStreamingReveal } from "@fireside/ui";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import { isApiError, type AgentLoopName } from "@fireside/api-client";
import { useAgentLoops, useAgentTemplates } from "../../entities/agents";
import { useModelDefaults } from "../../entities/settings/settings";
import { GLOBAL_SETTINGS_SECTIONS, globalSettingsPath } from "../../shared/modules";
import { AgentEngineBadge } from "../../shared/ui/AgentEngineBadge";
import { errorText } from "../../shared/i18n/errors";
import { Icon } from "../../shared/ui/Icon";
import { QueryState } from "../../shared/ui/QueryState";
import { useAuthoringWorkspace, type AuthoringScopeKind } from "./context";
import { AuthoringSources, ProposalReview } from "./ProposalReview";
import { WebResearchField } from "./WebResearchField";
import { AuthoringContent } from "./AuthoringContent";
import type { AuthoringMessage, AuthoringProposal } from "./types";
import { WorldProposalHistory } from "./WorldProposalHistory";

const SCOPE_LABELS: Record<AuthoringScopeKind, string> = { world: "世界", module: "模组", rule: "规则" };
const SCOPE_ICONS = { world: "world", module: "module", rule: "dice" } as const;

function AuthoringContextSummary() {
  const { context } = useAuthoringWorkspace();

  if (!context) return null;
  const scopeIcon = SCOPE_ICONS[context.scope];

  return <div className="authoring-context-summary" aria-label="当前工作区">
    <span className="authoring-context-scope">
      <Icon name={scopeIcon} size={13} />
      <span>{SCOPE_LABELS[context.scope]} · {context.workspaceTitle}</span>
    </span>
    <div className="authoring-context-doc">
      <Icon name={context.document ? "file" : scopeIcon} size={14} />
      <strong>{context.document ? context.document.name : "整个工作区"}</strong>
      {context.document ? <span className="authoring-context-badge">当前文档</span> : null}
    </div>
  </div>;
}

export function AuthoringSessionSelect() {
  const workspace = useAuthoringWorkspace();
  const hasTarget = Boolean(workspace.context && (workspace.target.worldId || workspace.target.moduleId));
  const loading = hasTarget && workspace.sessions.isPending;

  return <div className="authoring-session-bar"><Select aria-label="历史会话" value={workspace.target.sessionId ?? ""} placeholder={loading ? "正在读取会话…" : "新会话"} options={(workspace.sessions.data ?? []).map((session) => ({ value: session.id, label: session.title }))} disabled={workspace.busy || loading || !hasTarget} onChange={workspace.changeSession} /><Button disabled={workspace.busy || !hasTarget} onClick={workspace.newConversation}>新会话</Button>{workspace.sessions.isError ? <p className="authoring-session-error" role="alert">{errorText(workspace.sessions.error)}<Button loading={workspace.sessions.isFetching} onClick={() => { void workspace.sessions.refetch(); }}>重试</Button></p> : null}</div>;
}

/** Show the active workspace and document automatically, and expand history and settings on demand. */
export function AuthoringControls() {
  const workspace = useAuthoringWorkspace();
  const [expanded, setExpanded] = useState(false);
  const detailsId = useId();

  return <div className="authoring-controls">
    <div className="authoring-controls-bar"><AuthoringContextSummary /><Button variant="ghost" className="authoring-options-toggle" aria-label="会话选项" title="历史会话与运行设置" aria-expanded={expanded} aria-controls={detailsId} onClick={() => { setExpanded(!expanded); }}><Icon name="clock" size={17} /></Button></div>
    <div className="authoring-controls-details" id={detailsId} hidden={!expanded}><AuthoringSessionSelect /><AuthoringEngine />{expanded && (workspace.target.worldId || workspace.target.moduleId) ? <Disclosure className="authoring-world-proposals" label="历史提案"><WorldProposalHistory key={workspace.target.moduleId ?? workspace.target.worldId} target={workspace.target} /></Disclosure> : null}</div>
  </div>;
}

export function AuthoringEngine() {
  const loops = useAgentLoops();
  const templates = useAgentTemplates();
  const defaults = useModelDefaults();
  const template = templates.data?.find(t => t.role === "authoring_assistant");
  const name: AgentLoopName = template?.loop ?? loops.data?.find(item => item.active)?.name ?? "pydantic_ai";
  const engine = loops.data?.find(item => item.active);
  const model = template?.model;
  const forcedTest = defaults.data?.forced === "test" || defaults.data?.forced?.startsWith("test:");
  const effectiveModel = forcedTest ? defaults.data?.forced : model ?? defaults.data?.forced ?? defaults.data?.effective.default;
  const offline = (effectiveModel === "test" || effectiveModel?.startsWith("test:"));

  return <div className="authoring-engine">
    <AgentEngineBadge loop={name} />
    <div className="authoring-engine-details"><small><Link to={globalSettingsPath("agents")}>引擎设置</Link></small></div>
    {offline ? <Banner tone="warning">当前为离线测试模式，只返回固定示例，不能正常对话。{forcedTest ? "请移除启动时的测试模式配置并重启服务。" : <>请在<Link to={globalSettingsPath("models")}>{GLOBAL_SETTINGS_SECTIONS.models.label}</Link>和<Link to={globalSettingsPath("agents")}>{GLOBAL_SETTINGS_SECTIONS.agents.label}</Link>设置中选择真实服务。</>}</Banner> : null}
    {engine?.ready === false || engine?.available === false ? <Banner tone="warning">{engine.detail}</Banner> : null}
    {loops.isError ? <Banner tone="danger">{errorText(loops.error)}<Button onClick={() => { void loops.refetch(); }}>重新检查</Button></Banner> : null}
  </div>;
}

/** Reveal the accumulated reply progressively and notify the scrolling container. */
function StreamingReply({ content, live, saved, onGrow }: { content: string; live: boolean; saved: boolean; onGrow: () => void }) {
  const { shown } = useStreamingReveal(content, { from: saved ? content.length : 0, onProgress: onGrow });

  return <AuthoringContent content={content.slice(0, shown)} streaming={live || shown < content.length} />;
}

/** Both surfaces render this view; all editable state and requests live in the provider. */
export function AuthoringConversation({ withEngine = true }: { withEngine?: boolean }) {
  const workspace = useAuthoringWorkspace();
  const { target, detail, draft } = workspace;
  const messages = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(true);
  const autoTop = useRef<{ top: number; height: number } | null>(null);
  const [showLatest, setShowLatest] = useState(false);
  const [optionsOpen, setOptionsOpen] = useState(draft.webSearch);
  const optionsId = useId();

  /** Follow new text until the reader scrolls up. A larger panel can change scrollTop without a user scroll. */
  const followReply = () => {
    const node = messages.current;

    if (!node || !stickToBottom.current) return;
    const last = autoTop.current;

    if (last !== null && node.clientHeight === last.height && node.scrollTop < last.top - 2) {
      stickToBottom.current = false;
      setShowLatest(true);

      return;
    }

    node.scrollTop = node.scrollHeight;
    autoTop.current = { top: node.scrollTop, height: node.clientHeight };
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
  const hasTarget = Boolean(workspace.context && (target.worldId || target.moduleId));
  const docName = workspace.context?.document?.name;
  const workspaceTitle = workspace.context?.workspaceTitle;

  const emptyGreeting = docName
    ? `正在翻阅《${docName}》，想从哪开始？`
    : workspaceTitle
      ? `正在整理《${workspaceTitle}》，想从哪开始？`
      : "想从哪开始？";

  const emptyHint = draft.mode === "ask"
    ? "可以追问设定细节，或核查人物与线索的前后一致。"
    : "描述你想新建、补充或修改的内容，我会整理成提案交你审阅。";

  // Keep the current reply in the same article when the cache replaces its draft with the saved message.
  const lastMessage = detail.data?.messages.at(-1);
  const savedReply = detail.isSuccess && !workspace.sessionMismatch && lastMessage?.role === "assistant" && lastMessage.id === workspace.completedMessageId ? lastMessage : undefined;
  const savedProposal = savedReply && detail.data?.proposals.find(item => item.id === savedReply.proposal_id);
  const replyContent = savedReply ? (savedReply.content.trim() === savedProposal?.summary.trim() ? "" : savedReply.content) : workspace.streamingContent;

  const attachments = (message: AuthoringMessage, proposal?: AuthoringProposal) => proposal
    ? <ProposalReview key={proposal.id} proposal={proposal} compact />
    : <AuthoringSources citations={message.citations} worldId={target.worldId} moduleId={target.moduleId} />;

  const starters = authoringStarters[draft.mode];

  return <div className="authoring-conversation">
    {withEngine ? <AuthoringEngine /> : null}
    <div className="authoring-messages-shell">
      <div ref={messages} className="authoring-messages" role="log" aria-label="创作助手会话" aria-live="polite" aria-busy={workspace.sendingHere} onScroll={() => {
        const node = messages.current;

        if (node) { stickToBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 60; setShowLatest(!stickToBottom.current); }
      }}>
        {!hasTarget ? <p className="authoring-hint">正在读取当前工作区…</p> : workspace.sessionMismatch ? <Banner tone="danger">这段会话不属于当前工作区。请重新选择或新建会话。</Banner> : target.sessionId ? (workspace.sendingHere && detail.isPending ? null : <QueryState q={detail} loading="正在读取会话…">{(data) => data.messages.map((message) => {
          if (message.id === savedReply?.id) return null;
          const proposal = data.proposals.find((item) => item.id === message.proposal_id);

          return <article className={`authoring-message is-${message.role}`} key={message.id}><div className="authoring-message-role">{message.role === "user" ? "你" : "创作助手"}</div>{message.content.trim() !== proposal?.summary.trim() ? message.role === "user" ? <p className="authoring-preserve-lines">{message.content}</p> : <AuthoringContent content={message.content} /> : null}{attachments(message, proposal)}</article>;
        })}</QueryState>) : (
          <div className="authoring-chat-empty">
            <span className="authoring-chat-empty__icon" aria-hidden="true"><Icon name="spark" size={20} /></span>
            <h2>{emptyGreeting}</h2>
            <p className="authoring-chat-empty__hint">{emptyHint}</p>
            <div className="authoring-starters">
              {starters.map((starter) => (
                <Button
                  key={starter.label}
                  variant="ghost"
                  size="sm"
                  className="authoring-starter-chip"
                  disabled={workspace.busy || !hasTarget}
                  onClick={() => {
                    workspace.updateDraft({ content: starter.content });
                    messages.current?.closest(".authoring-conversation")?.querySelector<HTMLTextAreaElement>("textarea")?.focus();
                  }}
                >
                  {starter.label}
                </Button>
              ))}
            </div>
          </div>
        )}
        {workspace.pendingUserVisible ? <article className="authoring-message is-user is-pending"><div className="authoring-message-role">你</div><p className="authoring-preserve-lines">{workspace.sentContent}</p></article> : null}
        {savedReply || workspace.sendingHere || Boolean(workspace.sendError && workspace.streamingContent) ? <article key={workspace.replyId} className={`authoring-message is-assistant${savedReply ? "" : " is-streaming"}`}>
          <div className="authoring-message-role">创作助手</div>
          {replyContent ? <StreamingReply content={replyContent} live={workspace.sendingHere} saved={Boolean(savedReply)} onGrow={followReply} /> : null}
          {savedReply ? attachments(savedReply, savedProposal) : <div className={`authoring-stream-status${workspace.sendError ? " is-error" : ""}`} role="status">{workspace.sendingHere ? <span className="authoring-stream-dots" aria-hidden="true"><i /><i /><i /></span> : null}{workspace.sendError ? "回复中断，已收到的内容保留在这里" : workspace.streamingStatus || "正在查阅资料…"}</div>}
        </article> : null}
      </div>
    </div>
    {showLatest ? <div className="authoring-latest-row"><Button className="authoring-latest" onClick={() => {
      stickToBottom.current = true;

      if (messages.current) messages.current.scrollTop = messages.current.scrollHeight;
      setShowLatest(false);
    }}>查看最新回复<Icon name="arrow" size={13} /></Button></div> : null}
    <form className="authoring-composer" onSubmit={(event) => { event.preventDefault(); workspace.submit(); }}>
      <div className="authoring-composer-fields">
        {draft.selectedText ? <div className="authoring-selection-context"><span>所选文字：{draft.selectedText}</span><Button aria-label="移除选中文字" disabled={workspace.busy} onClick={() => { workspace.updateDraft({ selectedText: undefined, entityId: undefined }); }}><Icon name="close" size={16} /></Button></div> : null}
        {workspace.sendError ? <Banner tone="danger">{isApiError(workspace.sendError) && workspace.sendError.code === "E_CANCELLED" ? "已停止这次回复，输入与已收到文字仍保留，可调整后重新发送。" : errorText(workspace.sendError)}</Banner> : null}
        <div className="authoring-composer-box"><TextArea aria-label="向创作助手提问" value={draft.content} onChange={(content) => { workspace.updateDraft({ content }); }} rows={2} maxLength={12000} disabled={workspace.busy || workspace.sessionMismatch} placeholder={draft.mode === "ask" ? "查询人物、地点，或检查设定…" : "描述你想新建、补充或修改的内容…"} onKeyDown={(event) => { if (!event.nativeEvent.isComposing && (event.metaKey || event.ctrlKey) && event.key === "Enter") { event.preventDefault(); workspace.submit(); } }} />
          <div className="authoring-composer-toolbar">
            <Select<"edit" | "ask"> className="authoring-mode-select" aria-label="工作模式" value={draft.mode} options={[{ value: "edit", label: "创作与修改" }, { value: "ask", label: "只查询资料" }]} disabled={workspace.busy} onChange={(mode) => { workspace.updateDraft({ mode }); }} />
            <Button variant="ghost" className={`authoring-composer-options${draft.webSearch ? " is-active" : ""}`} aria-label="对话选项" title={draft.webSearch ? "对话选项 · 已开启联网补充" : "对话选项"} aria-expanded={optionsOpen} aria-controls={optionsId} onClick={() => { setOptionsOpen(!optionsOpen); }}><Icon name="settings" size={16} /></Button>
            {workspace.sendingHere ? <Button className="authoring-send" aria-label="停止回复" disabled={!workspace.canStop} loading={workspace.stopping} onClick={workspace.stop}><Icon name="stop" size={16} /><span>停止</span></Button> : <Button type="submit" variant="primary" className="authoring-send" aria-label={workspace.sendError ? "重试" : "发送"} disabled={!workspace.canSend}><span>{workspace.sendError ? "重试" : "发送"}</span><Icon name="arrow" size={16} /></Button>}
          </div>
          <div className="authoring-composer-options-content" id={optionsId} hidden={!optionsOpen}><WebResearchField compact value={draft.webSearch} onChange={(webSearch) => { workspace.updateDraft({ webSearch }); }} query={draft.searchQuery} onQueryChange={(searchQuery) => { workspace.updateDraft({ searchQuery }); }} disabled={workspace.busy} /></div>
        </div>
      </div>
      <div className="authoring-composer-footer">{draft.webSearch && !draft.searchQuery.trim() ? <small>填写搜索关键词后即可发送</small> : null}<small className="authoring-shortcut">Ctrl / ⌘ ↵ 发送</small></div>
    </form>
  </div>;
}
