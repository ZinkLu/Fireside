import type { EntityKind } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Banner, Button, Collapsible, Field, Select, TextArea } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useEntities, useFacts } from "../../entities/world";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { Icon } from "../../shared/ui/Icon";
import { authoringKeys, useAuthoringClient, useAuthoringProposals, useAuthoringSessions } from "./api";
import { QueryState } from "../../shared/ui/QueryState";
import { useAuthoring } from "./context";
import { ProposalReview } from "./ProposalReview";
import type { AuthoringProposal } from "./types";
import { WebResearchField } from "./WebResearchField";

export function WorldBuilder({ worldId }: { worldId: string }) {
  const client = useAuthoringClient();
  const openAssistant = useAuthoring();
  const [prompt, setPrompt] = useState("");
  const [kind, setKind] = useState<EntityKind | "">("");
  const [webSearch, setWebSearch] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const entities = useEntities(worldId).data?.filter((entity) => entity.status !== "archived") ?? [];
  const facts = useFacts(worldId, { layer: "world", effective: "true" }, "author");
  const sessions = useAuthoringSessions(worldId);
  const proposals = useAuthoringProposals(worldId);
  const [proposalLimit, setProposalLimit] = useState(5);
  const generate = useAction(() => client.POST<AuthoringProposal>(`/worlds/${worldId}/authoring/generate`, { body: { prompt: prompt.trim(), ...(kind ? { kind } : {}), web_search: webSearch, ...(webSearch ? { search_query: searchQuery.trim() } : {}) } }), { invalidate: [authoringKeys.sessions(worldId), authoringKeys.proposals(worldId)], onError: () => true });
  return <section className="world-builder" aria-label="世界观构建工作区">
    <div className="section-heading"><div><h2>构建基础世界观</h2><p className="authoring-hint">这里的词条与设定由该世界下的剧本共用。AI 生成的内容经你采纳后才会写入。</p></div><Button onClick={() => { openAssistant({ worldId }); }}><Icon name="spark" size={16} />创作助手</Button></div>
    <div className="authoring-build-grid">
      <section className="authoring-build-card authoring-drafting"><div className="authoring-card-title"><span className="authoring-card-icon"><Icon name="spark" /></span><h3>AI 起草</h3></div>
        <Field label="生成内容"><Select value={kind} onChange={setKind} disabled={generate.isPending} options={[{ value: "", label: "世界框架与基础设定" }, ...Object.entries(terms.entityKind).map(([value, label]) => ({ value: value as EntityKind, label: `${label}词条` }))]} /></Field>
        <Field label="创作要求（可选）" hint="留空时，根据已有资料给出新的构想；空白世界也可生成。"><TextArea value={prompt} onChange={setPrompt} rows={5} disabled={generate.isPending} maxLength={12000} placeholder="描述一个想法，或指定需要补全的设定…" /></Field>
        <WebResearchField value={webSearch} onChange={setWebSearch} query={searchQuery} onQueryChange={setSearchQuery} disabled={generate.isPending} />
        <Button className="button-primary" disabled={webSearch && !searchQuery.trim()} loading={generate.isPending} onClick={() => { generate.mutate(); }}>{generate.isPending ? "正在构建提案" : prompt.trim() ? "生成提案" : "帮我构思"}<Icon name="arrow" size={16} /></Button>
        {generate.isPending ? <p className="authoring-hint" role="status">正在结合已有 Wiki 起草，可能需要几分钟。</p> : null}
        {generate.error ? <Banner tone="danger">{errorText(generate.error)}</Banner> : null}
      </section>
      <div className="authoring-build-options">
        <section className="authoring-build-card"><div className="authoring-card-title"><span className="authoring-card-icon"><Icon name="upload" /></span><h3>从小说或资料导入</h3></div><p>上传文本，提取人物、地点、组织与世界规则，逐项核对原文后收录。</p><Link className="button" to={`/import?kind=novel&into=${worldId}`}>选择资料文件<Icon name="arrow" size={15} /></Link><small className="authoring-hint">支持 TXT、Markdown、JSON。PDF 取决于工作空间配置。</small></section>
        <section className="authoring-build-card"><div className="authoring-card-title"><span className="authoring-card-icon"><Icon name="book" /></span><h3>编辑基础 Wiki</h3></div><div className="authoring-world-counts"><strong>{entities.length}<span>个词条</span></strong><strong>{facts.data?.length ?? "—"}<span>条基础设定</span></strong></div><div className="toolbar"><Link className="button" to={`/worlds/${worldId}?tab=entities`}>人物与事物</Link><Link className="button" to={`/worlds/${worldId}?tab=facts`}>基础设定</Link></div><small className="authoring-hint">编辑档案时可选中文字，交给 AI 创建关联词条。</small></section>
        <section className="authoring-build-card authoring-query-card"><div className="authoring-card-title"><Icon name="search" /><h3>检查与拓展</h3></div><div className="authoring-quick-actions"><Button onClick={() => { openAssistant({ worldId, mode: "ask", prompt: "请检查当前基础 Wiki 的设定矛盾与资料缺口，引用已有词条说明。" }); }}>检查设定一致性</Button><Button onClick={() => { openAssistant({ worldId, mode: "edit", prompt: "请根据已有词条补充人物、组织与地点之间的联系，保持现有设定一致。" }); }}>补充关系与背景</Button><Button onClick={() => { openAssistant({ worldId, mode: "ask" }); }}>查询世界资料</Button></div></section>
      </div>
    </div>
    <QueryState q={proposals} loading="正在读取已保存的提案…">{(items) => {
      const pending = items.filter((item) => item.status === "pending");
      const resolved = items.filter((item) => item.status !== "pending");
      return <div className="authoring-saved-proposals">{pending.length ? <h3>待审阅提案 · {pending.length}</h3> : null}{pending.slice(0, proposalLimit).map((proposal) => <ProposalReview key={proposal.id} proposal={proposal} />)}{pending.length > proposalLimit ? <Button onClick={() => { setProposalLimit(proposalLimit + 5); }}>查看更多提案</Button> : null}{resolved.length ? <Collapsible summary={`已处理提案 · ${String(resolved.length)}`}>{resolved.slice(0, proposalLimit).map((proposal) => <ProposalReview key={proposal.id} proposal={proposal} />)}{resolved.length > proposalLimit ? <Button onClick={() => { setProposalLimit(proposalLimit + 5); }}>查看更多记录</Button> : null}</Collapsible> : null}</div>;
    }}</QueryState>
    {sessions.data?.length ? <div className="authoring-history"><span>已保存 {sessions.data.length} 个创作会话</span><Button onClick={() => { openAssistant({ worldId }); }}>查看会话与提案<Icon name="arrow" size={15} /></Button></div> : null}
  </section>;
}
