import type { Entity, Fact, Knowledge, ScreenView } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { type AsSeat } from "@fireside/domain";
import { Button, Dialog, Select, TextInput } from "@fireside/ui";
import { useState } from "react";
import { Link } from "react-router";
import { useEntities, useFactDetail, useFacts } from "../entities/world";
import { FactActions } from "../features/factActions";
import { Icon } from "../shared/ui/Icon";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { QueryState } from "../shared/ui/QueryState";
import "./world-experience.css";
import "./wiki/wiki.css";

const SOURCES: Record<string, string> = { import: "导入", handwritten: "作者手写", driver: "驱动席写入", adopted: "从故事中收录", picked: "从其他平行线带入", promoted: "收进世界", revision: "修订" };
// Character DTOs intentionally omit provenance even though author DTOs require it.
const sourceOf = (fact: Partial<Fact>) => fact.provenance;
function knowsText(f: Fact, names: Map<string, string>, isAuthor: boolean) {
  const knowledge: Partial<Knowledge> = f.knowledge;
  if (knowledge.scope === "common") return "共同常识";
  if (!isAuthor) return "你知道的秘密";
  return `仅${(knowledge.known_by ?? []).map((id) => names.get(id) ?? "未命名人物").join("、") || "驱动席"}知晓`;
}

function LayerLabel({ layer }: { layer: Fact["layer"] }) {
  return <span className={`wiki-layer-label${layer === "channel" ? " is-overlay" : ""}`}><Icon name={layer === "channel" ? "branch" : "book"} size={12} />{layer === "world" ? "世界基础" : "剧本 Overlay"}</span>;
}

function FactSources({ ids, channelId, branchId, asSeat }: { ids: string[]; channelId?: string; branchId?: string; asSeat: AsSeat }) {
  const client = useClient();
  const screen = useQuery({
    queryKey: qk.screen(channelId ?? "", branchId ?? "canon", asSeat),
    queryFn: () => client.GET<ScreenView>(`/channels/${String(channelId)}/screen`, { query: { branch: branchId } }),
    enabled: Boolean(channelId && branchId),
  });
  if (!channelId || !branchId) return <p className="world-muted">{ids.length} 条来源事件，可在对应剧本的事件记录中查看。</p>;
  return <QueryState q={screen} loading="正在确认来源事件…">{(data) => {
    const available = new Set(data.acts.flatMap((block) => block.events.map((event) => event.id)));
    return <div className="wiki-fact-sources">{ids.map((id, i) => available.has(id)
      ? <Link key={id} to={`/channels/${channelId}/world?${new URLSearchParams({ tab: "events", branch: branchId, event: id })}`}>事件 {i + 1} <span aria-hidden>↗</span></Link>
      : <span className="world-muted" key={id}>事件 {i + 1} · 当前平行线未包含此事件</span>)}</div>;
  }}</QueryState>;
}

function FactDetailDialog({ fact, asSeat, editable, characters, names, branchId, channelId, onClose }: {
  fact: Fact; asSeat: AsSeat; editable: boolean; characters: Entity[]; names: Map<string, string>; branchId?: string; channelId?: string; onClose: () => void;
}) {
  const q = useFactDetail(fact.id, asSeat);
  const isAuthor = asSeat === "author";
  const causes: Record<string, string> = { event: "随事件终止", resolution: "相抵处理", revision: "被新修订替代", retract: "已撤回" };
  return <Dialog open onClose={onClose} title="设定详情"><QueryState q={q}>{(d) => <div className="wiki-fact-detail">
    <div className="wiki-fact-meta"><LayerLabel layer={d.layer} /><span>{knowsText(d, names, isAuthor)}</span><span>{fact.effective === false ? "当前未生效" : "当前生效"}</span></div>
    <blockquote>{d.statement}</blockquote>
    <dl>
      <dt>归属</dt><dd>{d.layer === "world" ? "世界基础设定" : "当前剧本的衍生设定"}</dd>
      {isAuthor ? <><dt>来源</dt><dd>{SOURCES[sourceOf(d)?.kind ?? ""] ?? "故事记录"}</dd></> : null}
      {typeof fact.born_depth === "number" ? <><dt>写入位置</dt><dd>第 {fact.born_depth} 幕</dd></> : null}
      {d.tags.length ? <><dt>标签</dt><dd>{d.tags.join(" · ")}</dd></> : null}
      {isAuthor && d.references ? <><dt>故事引用</dt><dd>{d.references.count} 次{typeof d.references.last_depth === "number" ? ` · 最近在第 ${String(d.references.last_depth)} 幕` : ""}</dd></> : null}
    </dl>
    {isAuthor && sourceOf(d)?.source_event_ids?.length ? <section><h3>来源事件</h3><FactSources ids={sourceOf(d)?.source_event_ids ?? []} channelId={channelId} branchId={branchId} asSeat={asSeat} /></section> : null}
    {isAuthor && d.revision_chain?.length ? <section><h3>修订记录</h3><ol className="world-history">{d.revision_chain.map((f) => <li key={f.id}><p>{f.statement}</p><small>{new Date(f.created_at).toLocaleDateString("zh-CN")}</small></li>)}</ol></section> : null}
    {isAuthor && d.terminations?.length ? <section><h3>终止记录</h3><ul className="world-history">{d.terminations.map((t) => <li key={t.id}><p>{causes[t.cause] ?? "已变更"}{t.note ? ` · ${t.note}` : ""}</p><small>{t.act_id ? "在对应幕及其后续生效" : "在整个世界中生效"}</small></li>)}</ul></section> : null}
    {editable && isAuthor ? <section className="wiki-fact-management"><h3>管理设定</h3><p>{fact.layer === "world" ? "修改世界基础设定会影响使用它的其他剧本。" : "修订或撤回会影响引用这条设定的其他平行线。收进世界后，它将成为所有剧本共用的基础设定。"}</p><FactActions fact={d} characters={characters} /></section> : null}
  </div>}</QueryState></Dialog>;
}

export function FactsPanel({ worldId, query, asSeat, editable, showLayer = true, navigationBranchId }: {
  worldId: string; query: Record<string, string | undefined>; asSeat: AsSeat; editable: boolean; showLayer?: boolean; navigationBranchId?: string;
}) {
  const [layer, setLayer] = useState<"" | "world" | "channel">("");
  const [search, setSearch] = useState("");
  const [visibility, setVisibility] = useState<"" | "common" | "secret">("");
  const [status, setStatus] = useState<"active" | "all" | "inactive">("active");
  const [detailId, setDetailId] = useState<string | null>(null);
  const facts = useFacts(worldId, { ...query, layer: query.layer ?? (layer || undefined) }, asSeat);
  const detail = facts.data?.find((fact) => fact.id === detailId);
  const linkBranch = navigationBranchId ?? query.branch;
  const entities = useEntities(worldId).data ?? [];
  const names = new Map(entities.map((e) => [e.id, e.name]));
  const characters = entities.filter((e) => e.kind === "character" && e.status !== "archived");
  const reset = () => { setSearch(""); setLayer(""); setVisibility(""); setStatus("active"); };
  const hrefFor = (id: string) => query.channel
    ? `/channels/${query.channel}/world?${new URLSearchParams({ tab: "entities", entity: id, ...(linkBranch ? { branch: linkBranch } : {}) })}`
    : `/worlds/${worldId}?${new URLSearchParams({ tab: "entities", entity: id })}`;
  return <section className="wiki-facts" aria-label="设定索引">
    <div className="wiki-facts-toolbar">
      <div className="wiki-facts-search"><Icon name="search" size={17} /><TextInput aria-label="搜索设定" value={search} onChange={setSearch} placeholder="搜索内容、人物或标签" /></div>
      <div className="wiki-facts-filters">{showLayer && !query.layer ? <Select aria-label="设定所属范围" value={layer} placeholder="全部来源" options={[{ value: "world", label: "世界基础" }, { value: "channel", label: "剧本 Overlay" }]} onChange={setLayer} /> : null}
        <Select aria-label="设定的知情范围" value={visibility} placeholder="全部知情范围" options={[{ value: "common", label: "共同常识" }, { value: "secret", label: "秘密" }]} onChange={setVisibility} />
        {asSeat === "author" && !query.effective ? <Select aria-label="设定状态" value={status} options={[{ value: "active", label: "当前生效" }, { value: "all", label: "全部记录" }, { value: "inactive", label: "已失效" }]} onChange={setStatus} /> : null}
      </div>
    </div>
    <QueryState q={facts}>{(fs) => {
      const relatedIds = (f: Fact) => f.structured ? [f.structured.subject, ...(typeof f.structured.object === "string" ? [f.structured.object] : [])].filter((id, i, a) => a.indexOf(id) === i) : [];
      const needle = search.trim().toLocaleLowerCase();
      const visible = fs.filter((f) => (!visibility || f.knowledge.scope === visibility)
        && (query.effective === "true" || status === "all" || (status === "active" ? f.effective !== false : f.effective === false))
        && (!needle || [f.statement, ...f.tags, ...relatedIds(f).map((id) => names.get(id) ?? "")].join(" ").toLocaleLowerCase().includes(needle)));
      return <>
        <div className="wiki-facts-caption" role="status"><span>{visible.length} 条设定</span><span>{query.layer === "channel" ? "由当前平行线派生" : query.layer === "world" ? "世界共用的基础内容" : query.branch ? "基于当前平行线" : "世界设定"}</span></div>
        {visible.length ? <div className="wiki-fact-list">{visible.map((f, index) => <article className={`wiki-fact${f.effective === false ? " is-inactive" : ""}`} key={f.id}>
          <span className="wiki-fact-number" aria-hidden>{String(index + 1).padStart(2, "0")}</span>
          <div><div className="wiki-fact-meta"><LayerLabel layer={f.layer} /><span>{knowsText(f, names, asSeat === "author")}</span>{f.effective === false ? <span>已失效</span> : null}{typeof f.born_depth === "number" ? <span>第 {f.born_depth} 幕</span> : null}</div>
            <p className="wiki-fact-statement">{f.statement}</p>
            {relatedIds(f).length ? <div className="wiki-fact-related">{relatedIds(f).map((id) => <Link to={hrefFor(id)} key={id}>{names.get(id) ?? "查看关联档案"}</Link>)}</div> : null}
            {f.tags.length ? <div className="world-tags">{f.tags.map((t) => <span key={t}>{t}</span>)}</div> : null}
            <div className="wiki-fact-footer"><Button onClick={() => { setDetailId(f.id); }}>详情与来源 <span aria-hidden>↗</span></Button>{asSeat === "author" ? <small>{SOURCES[sourceOf(f)?.kind ?? ""] ?? "故事记录"}</small> : null}</div>
          </div>
        </article>)}</div> : <div className="wiki-empty"><Icon name="book" size={28} /><h3>{needle || visibility || layer || status !== "active" ? "没有符合条件的设定" : query.layer === "channel" ? "当前平行线暂无 Overlay 设定" : "暂无生效设定"}</h3>{needle || visibility || layer || status !== "active" ? <Button onClick={reset}>清除筛选</Button> : query.layer === "channel" ? <p>故事中收录的设定会显示在这里。</p> : null}</div>}
      </>;
    }}</QueryState>
    {detail ? <FactDetailDialog key={`${asSeat}:${detail.id}`} fact={detail} asSeat={asSeat} editable={editable} characters={characters} names={names} branchId={linkBranch} channelId={query.channel} onClose={() => { setDetailId(null); }} /> : null}
  </section>;
}
