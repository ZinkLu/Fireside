import authoringStyles from "./authoring.module.css";
// glossary-exception: Read-only YAML model status and diagnostics.
import { authoringStarters } from "./model";
import { Banner, Button, Disclosure, FollowLatestCue, Select, TextArea, useFollowLatest, Icon } from "@fireside/ui";
import { useStreamingReveal } from "@fireside/play-ui";
import { useEffect, useId, useRef, useState } from "react";
import { isApiError } from "@fireside/api-client";
import { useRuntimePolicy } from "@/entities/models";
import { AgentEngineBadge } from "./AgentEngineBadge";
import { errorText } from "@/shared/i18n/errors";
import { QueryState } from "@/entities/queries";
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

  return <div className={authoringStyles["authoring-context-summary"]} aria-label="当前工作区">
    <span className={authoringStyles["authoring-context-scope"]}>
      <Icon name={scopeIcon} size={13} />
      <span>{SCOPE_LABELS[context.scope]} · {context.workspaceTitle}</span>
    </span>
    <div className={authoringStyles["authoring-context-doc"]}>
      <Icon name={context.document ? "file" : scopeIcon} size={14} />
      <strong>{context.document ? context.document.name : "整个工作区"}</strong>
      {context.document ? <span className={authoringStyles["authoring-context-badge"]}>当前文档</span> : null}
    </div>
  </div>;
}

export function AuthoringSessionSelect() {
  const workspace = useAuthoringWorkspace();
  const hasTarget = Boolean(workspace.context && (workspace.target.worldId || workspace.target.moduleId));
  const loading = hasTarget && workspace.sessions.isPending;

  return <div className={authoringStyles["authoring-session-bar"]}><Select triggerClassName={authoringStyles["authoring-choice-control"]} aria-label="历史会话" value={workspace.target.sessionId ?? ""} placeholder={loading ? "正在读取会话…" : "新会话"} options={(workspace.sessions.data ?? []).map((session) => ({ value: session.id, label: session.title }))} disabled={workspace.busy || loading || !hasTarget} onChange={workspace.changeSession} /><Button disabled={workspace.busy || !hasTarget} onClick={workspace.newConversation}>新会话</Button>{workspace.sessions.isError ? <p className={authoringStyles["authoring-session-error"]} role="alert">{errorText(workspace.sessions.error)}<Button loading={workspace.sessions.isFetching} onClick={() => { void workspace.sessions.refetch(); }}>重试</Button></p> : null}</div>;
}

/** Show the active workspace and document automatically, and expand history and settings on demand. */
export function AuthoringControls() {
  const workspace = useAuthoringWorkspace();
  const [expanded, setExpanded] = useState(false);
  const detailsId = useId();

  return <div className={authoringStyles["authoring-controls"]}>
    <div className={authoringStyles["authoring-controls-bar"]}><AuthoringContextSummary /><Button variant="ghost" className={authoringStyles["authoring-options-toggle"]} aria-label="会话选项" title="历史会话与运行设置" aria-expanded={expanded} aria-controls={detailsId} onClick={() => { setExpanded(!expanded); }}><Icon name="clock" size={17} /></Button></div>
    <div className={authoringStyles["authoring-controls-details"]} id={detailsId} hidden={!expanded}><AuthoringSessionSelect /><AuthoringEngine />{expanded && (workspace.target.worldId || workspace.target.moduleId) ? <Disclosure className={authoringStyles["authoring-world-proposals"]} label="历史提案"><WorldProposalHistory key={workspace.target.moduleId ?? workspace.target.worldId} target={workspace.target} /></Disclosure> : null}</div>
  </div>;
}

export function AuthoringEngine() {
  const policy = useRuntimePolicy();
  const offline = policy.data?.test_model ?? false;

  return <div className={authoringStyles["authoring-engine"]}>
    {policy.data ? <AgentEngineBadge loop={policy.data.authoring_loop} /> : null}
    <div className={authoringStyles["authoring-engine-details"]}><small>由服务端 YAML 配置</small></div>
    {offline ? <Banner tone="warning">当前为离线测试模式，只返回固定示例，不能正常对话。请在 YAML 中声明真实服务、模型与默认槽位，移除测试模式配置并重启服务。</Banner> : null}
    {policy.isError ? <Banner tone="danger">{errorText(policy.error)}<Button onClick={() => { void policy.refetch(); }}>重新检查</Button></Banner> : null}
  </div>;
}

/** Reveal the accumulated reply progressively and notify the scrolling container. */
function StreamingReply({ content, live, saved, onGrow }: { content: string; live: boolean; saved: boolean; onGrow: (shown: number) => void }) {
  const { shown } = useStreamingReveal(content, { from: saved ? content.length : 0, onProgress: onGrow });

  return <AuthoringContent content={content.slice(0, shown)} streaming={live || shown < content.length} />;
}

/** Both surfaces render this view; all editable state and requests live in the provider. */
export function AuthoringConversation({ withEngine = true }: { withEngine?: boolean }) {
  const workspace = useAuthoringWorkspace();
  const { target, detail, draft } = workspace;
  const messages = useRef<HTMLDivElement>(null);
  const [revealPulse, setRevealPulse] = useState(0);
  const [optionsOpen, setOptionsOpen] = useState(draft.webSearch);
  const optionsId = useId();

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

  const follow = useFollowLatest({
    container: messages,
    active: workspace.sendingHere,
    pulse: (detail.data?.messages.length ?? 0) + workspace.streamingContent.length + (savedReply?.content.length ?? 0) + revealPulse,
    itemPulse: detail.data?.messages.length,
    viewKey: target.sessionId ?? "new",
  });

  const { jumpToLatest } = follow;
  useEffect(() => {
    if (workspace.sendingHere) jumpToLatest();
  }, [workspace.sendingHere, jumpToLatest]);

  return <div className={authoringStyles["authoring-conversation"]}>
    {withEngine ? <AuthoringEngine /> : null}
    <div className={authoringStyles["authoring-messages-shell"]}>
      <div ref={messages} className={authoringStyles["authoring-messages"]} role="log" aria-label="创作助手会话" aria-live="polite" aria-busy={workspace.sendingHere}>
        {!hasTarget ? <p className={authoringStyles["authoring-hint"]}>正在读取当前工作区…</p> : workspace.sessionMismatch ? <Banner tone="danger">这段会话不属于当前工作区。请重新选择或新建会话。</Banner> : target.sessionId ? (workspace.sendingHere && detail.isPending ? null : <QueryState q={detail} loading="正在读取会话…">{(data) => data.messages.map((message) => {
          if (message.id === savedReply?.id) return null;
          const proposal = data.proposals.find((item) => item.id === message.proposal_id);

          return <article className={`${authoringStyles["authoring-message"]} is-${message.role}`} key={message.id}><div className={authoringStyles["authoring-message-role"]}>{message.role === "user" ? "你" : "创作助手"}</div>{message.content.trim() !== proposal?.summary.trim() ? message.role === "user" ? <p className={authoringStyles["authoring-preserve-lines"]}>{message.content}</p> : <AuthoringContent content={message.content} /> : null}{attachments(message, proposal)}</article>;
        })}</QueryState>) : (
          <div className={authoringStyles["authoring-chat-empty"]}>
            <span className={authoringStyles["authoring-chat-empty__icon"]} aria-hidden="true"><Icon name="spark" size={20} /></span>
            <h2>{emptyGreeting}</h2>
            <p className={authoringStyles["authoring-chat-empty__hint"]}>{emptyHint}</p>
            <div className={authoringStyles["authoring-starters"]}>
              {starters.map((starter) => (
                <Button
                  key={starter.label}
                  variant="ghost"
                  size="sm"
                  data-testid="authoring-starter-chip" className={authoringStyles["authoring-starter-chip"]}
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
        {workspace.pendingUserVisible ? <article className={`${authoringStyles["authoring-message"]} is-user is-pending`}><div className={authoringStyles["authoring-message-role"]}>你</div><p className={authoringStyles["authoring-preserve-lines"]}>{workspace.sentContent}</p></article> : null}
        {savedReply || workspace.sendingHere || Boolean(workspace.sendError && workspace.streamingContent) ? <article key={workspace.replyId} className={`${authoringStyles["authoring-message"]} is-assistant${savedReply ? "" : " is-streaming"}`}>
          <div className={authoringStyles["authoring-message-role"]}>创作助手</div>
          {replyContent ? <StreamingReply content={replyContent} live={workspace.sendingHere} saved={Boolean(savedReply)} onGrow={setRevealPulse} /> : null}
          {savedReply ? attachments(savedReply, savedProposal) : <div data-testid="authoring-stream-status" className={`${authoringStyles["authoring-stream-status"]}${workspace.sendError ? " is-error" : ""}`} role="status">{workspace.sendingHere ? <span className={authoringStyles["authoring-stream-dots"]} aria-hidden="true"><i /><i /><i /></span> : null}{workspace.sendError ? "回复中断，已收到的内容保留在这里" : workspace.streamingStatus || "正在查阅资料…"}</div>}
        </article> : null}
      </div>
    </div>
    {follow.away ? <div className={authoringStyles["authoring-latest-row"]}><FollowLatestCue className={authoringStyles["authoring-jump-latest"]} away={follow.away} label="查看最新回复" onJump={follow.jumpToLatest} /></div> : null}
    <form className={authoringStyles["authoring-composer"]} onSubmit={(event) => { event.preventDefault(); workspace.submit(); }}>
      <div className={authoringStyles["authoring-composer-fields"]}>
        {draft.selectedText ? <div className={authoringStyles["authoring-selection-context"]}><span>所选文字：{draft.selectedText}</span><Button aria-label="移除选中文字" disabled={workspace.busy} onClick={() => { workspace.updateDraft({ selectedText: undefined, entityId: undefined }); }}><Icon name="close" size={16} /></Button></div> : null}
        {workspace.sendError ? <Banner tone="danger">{isApiError(workspace.sendError) && workspace.sendError.code === "E_CANCELLED" ? "已停止这次回复，输入与已收到文字仍保留，可调整后重新发送。" : errorText(workspace.sendError)}</Banner> : null}
        <div className={authoringStyles["authoring-composer-box"]}><TextArea aria-label="向创作助手提问" value={draft.content} onChange={(content) => { workspace.updateDraft({ content }); }} rows={2} maxLength={12000} disabled={workspace.busy || workspace.sessionMismatch} placeholder={draft.mode === "ask" ? "查询人物、地点，或检查设定…" : "描述你想新建、补充或修改的内容…"} onKeyDown={(event) => { if (!event.nativeEvent.isComposing && (event.metaKey || event.ctrlKey) && event.key === "Enter") { event.preventDefault(); workspace.submit(); } }} />
          <div className={authoringStyles["authoring-composer-toolbar"]}>
            <Select<"edit" | "ask"> triggerClassName={authoringStyles["authoring-choice-control"]} className={authoringStyles["authoring-mode-select"]} aria-label="工作模式" value={draft.mode} options={[{ value: "edit", label: "创作与修改" }, { value: "ask", label: "只查询资料" }]} disabled={workspace.busy} onChange={(mode) => { workspace.updateDraft({ mode }); }} />
            <Button variant="ghost" className={`${authoringStyles["authoring-composer-options"]}${draft.webSearch ? " is-active" : ""}`} aria-label="对话选项" title={draft.webSearch ? "对话选项 · 已开启联网补充" : "对话选项"} aria-expanded={optionsOpen} aria-controls={optionsId} onClick={() => { setOptionsOpen(!optionsOpen); }}><Icon name="settings" size={16} /></Button>
            {workspace.sendingHere ? <Button className={authoringStyles["authoring-send"]} aria-label="停止回复" disabled={!workspace.canStop} loading={workspace.stopping} onClick={workspace.stop}><Icon name="stop" size={16} /><span>停止</span></Button> : <Button type="submit" variant="primary" className={authoringStyles["authoring-send"]} aria-label={workspace.sendError ? "重试" : "发送"} disabled={!workspace.canSend}><span>{workspace.sendError ? "重试" : "发送"}</span><Icon name="arrow" size={16} /></Button>}
          </div>
          <div className={authoringStyles["authoring-composer-options-content"]} id={optionsId} hidden={!optionsOpen}><WebResearchField compact value={draft.webSearch} onChange={(webSearch) => { workspace.updateDraft({ webSearch }); }} query={draft.searchQuery} onQueryChange={(searchQuery) => { workspace.updateDraft({ searchQuery }); }} disabled={workspace.busy} /></div>
        </div>
      </div>
      <div className={authoringStyles["authoring-composer-footer"]}>{draft.webSearch && !draft.searchQuery.trim() ? <small>填写搜索关键词后即可发送</small> : null}<small className={authoringStyles["authoring-shortcut"]}>Ctrl / ⌘ ↵ 发送</small></div>
    </form>
  </div>;
}
