import type { EntityKind } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Banner, Button, Collapsible, Field, Select, TextArea } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { Icon } from "../../shared/ui/Icon";
import { QueryState } from "../../shared/ui/QueryState";
import { authoringKeys, useAuthoringClient, useAuthoringProposals } from "./api";
import { useAuthoring } from "./context";
import { ProposalReview } from "./ProposalReview";
import type { AuthoringProposal } from "./types";
import { WebResearchField } from "./WebResearchField";

function proposalLabel(proposal: AuthoringProposal) {
  const summary = proposal.summary.trim().replace(/\s+/g, " ");
  const title = summary.length > 52 ? `${summary.slice(0, 52)}…` : summary || "变更提案";
  const time = new Date(proposal.created_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  return `${title} · ${time}`;
}

export function WorldBuilder({ worldId }: { worldId: string }) {
  const client = useAuthoringClient();
  const openAssistant = useAuthoring();
  const [task, setTask] = useState<"draft" | "review">("draft");
  const [proposalStatus, setProposalStatus] = useState<"pending" | "resolved">("pending");
  const [selectedId, setSelectedId] = useState("");
  const [prompt, setPrompt] = useState("");
  const [kind, setKind] = useState<EntityKind | "">("");
  const [webSearch, setWebSearch] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const proposals = useAuthoringProposals(worldId);
  const pendingCount = proposals.data?.filter((proposal) => proposal.status === "pending").length;
  const generate = useAction(() => client.POST<AuthoringProposal>(`/worlds/${worldId}/authoring/generate`, {
    body: { prompt: prompt.trim(), ...(kind ? { kind } : {}), web_search: webSearch, ...(webSearch ? { search_query: searchQuery.trim() } : {}) },
  }), {
    invalidate: [authoringKeys.sessions(worldId), authoringKeys.proposals(worldId)],
    onSuccess: (proposal) => { setSelectedId(proposal.id); setProposalStatus("pending"); setTask("review"); },
    onError: () => true,
  });
  const needsSearchQuery = webSearch && !searchQuery.trim();

  return <section className="world-builder" aria-label="世界观构建工作区">
    <div className="authoring-builder-heading">
      <h2>{task === "draft" ? "起草设定" : "审阅提案"}</h2>
      <div className="authoring-builder-actions">
        <Button onClick={() => { setTask(task === "draft" ? "review" : "draft"); }}>{task === "draft" ? `审阅提案${pendingCount ? ` · ${String(pendingCount)} 待审` : ""}` : "起草新提案"}</Button>
        <Button className="button-ghost" onClick={() => { openAssistant({ worldId }); }}>创作助手</Button>
      </div>
    </div>
    {generate.isPending ? <p className="authoring-build-status" role="status">正在结合已有 Wiki 起草，可能需要几分钟。{task === "review" ? <Button onClick={() => { setTask("draft"); }}>查看起草内容</Button> : null}</p> : null}
    {generate.error ? <Banner tone="danger">{errorText(generate.error)}</Banner> : null}
    {task === "draft" && proposals.isError ? <Banner tone="danger" action={<Button loading={proposals.isFetching} onClick={() => { void proposals.refetch(); }}>重试</Button>}>已保存的提案暂时无法读取。{errorText(proposals.error)}</Banner> : null}

    {task === "draft" ? <>
      <form className="authoring-draft-form" onSubmit={(event) => { event.preventDefault(); if (!generate.isPending && !needsSearchQuery) generate.mutate(); }}>
        <p className="authoring-hint">提案经采纳后写入世界 Wiki。</p>
        <Field label="创作要求（可选）" hint="留空则根据已有资料起草；也支持空白世界。"><TextArea value={prompt} onChange={setPrompt} rows={5} disabled={generate.isPending} maxLength={12000} placeholder="描述需要新建或补充的设定…" /></Field>
        <Collapsible summary={<><span>生成选项</span><small>{kind ? `${terms.entityKind[kind]}词条` : "世界框架与基础设定"}{webSearch ? " · 联网" : ""}</small></>}>
          <Field label="生成内容"><Select value={kind} onChange={setKind} disabled={generate.isPending} options={[{ value: "", label: "世界框架与基础设定" }, ...Object.entries(terms.entityKind).map(([value, label]) => ({ value: value as EntityKind, label: `${label}词条` }))]} /></Field>
          <WebResearchField value={webSearch} onChange={setWebSearch} query={searchQuery} onQueryChange={setSearchQuery} disabled={generate.isPending} />
        </Collapsible>
        {needsSearchQuery ? <p className="authoring-hint">请在生成选项中填写搜索关键词，或关闭联网补充。</p> : null}
        <Button type="submit" className="button-primary" disabled={needsSearchQuery} loading={generate.isPending}>{generate.isPending ? "正在生成提案" : "生成提案"}<Icon name="arrow" size={16} /></Button>
      </form>
      <Collapsible className="authoring-build-tools" summary="导入与资料检查">
        <section><h3>导入小说或资料</h3><p>提取人物、地点和设定，核对原文后收录。</p><Link className="button" to={`/import?kind=novel&into=${worldId}`}>选择资料文件<Icon name="arrow" size={15} /></Link><small className="authoring-hint">支持 TXT、Markdown、JSON。PDF 取决于工作空间配置。</small></section>
        <section><h3>检查与补充</h3><div className="authoring-quick-actions"><Button onClick={() => { openAssistant({ worldId, mode: "ask", prompt: "请检查当前基础 Wiki 的设定矛盾与资料缺口，引用已有词条说明。" }); }}>检查设定一致性</Button><Button onClick={() => { openAssistant({ worldId, mode: "edit", prompt: "请根据已有词条补充人物、组织与地点之间的联系，保持现有设定一致。" }); }}>补充关系与背景</Button><Button onClick={() => { openAssistant({ worldId, mode: "ask" }); }}>查询世界资料</Button></div></section>
      </Collapsible>
    </> : <QueryState q={proposals} loading="正在读取已保存的提案…">{(items) => {
      const pending = items.filter((proposal) => proposal.status === "pending");
      const resolved = items.filter((proposal) => proposal.status !== "pending");
      const visible = proposalStatus === "pending" ? pending : resolved;
      const selected = visible.find((proposal) => proposal.id === selectedId) ?? visible.at(0);
      return <div className="authoring-proposal-browser">
        <div className="authoring-review-controls">
          <Field label="提案状态"><Select value={proposalStatus} onChange={(status) => { setProposalStatus(status); setSelectedId(""); }} options={[{ value: "pending", label: `待审阅 · ${String(pending.length)}` }, { value: "resolved", label: `已处理 · ${String(resolved.length)}` }]} /></Field>
          {selected ? <Field label="选择提案"><Select value={selected.id} onChange={setSelectedId} options={visible.map((proposal) => ({ value: proposal.id, label: proposalLabel(proposal) }))} /></Field> : null}
        </div>
        {selected ? <ProposalReview key={selected.id} proposal={selected} /> : <div className="authoring-review-empty"><p>{proposalStatus === "pending" ? "暂无待审阅提案。" : "暂无已处理提案。"}</p><Button onClick={() => { setTask("draft"); }}>起草设定</Button>{proposalStatus === "pending" && resolved.length ? <Button onClick={() => { setProposalStatus("resolved"); }}>查看已处理提案</Button> : null}</div>}
      </div>;
    }}</QueryState>}
  </section>;
}
