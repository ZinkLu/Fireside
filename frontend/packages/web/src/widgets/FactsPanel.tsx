import type { Entity, Fact, Knowledge } from "@fireside/api-client";
import { terms, type AsSeat } from "@fireside/domain";
import { Button, Dialog, Select, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useEntities, useFactDetail, useFacts } from "../entities/world";
import { FactActions } from "../features/factActions";
import { QueryState } from "../shared/ui/QueryState";
import "./world-experience.css";

function knowsText(f: Fact, names: Map<string, string>, isAuthor: boolean) {
  const knowledge: Partial<Knowledge> = f.knowledge;
  if (knowledge.scope === "common") return "所有人知道";
  if (!isAuthor) return "你知道的秘密";
  return `只有${(knowledge.known_by ?? []).map((id) => names.get(id) ?? "某人").join("、") || "驱动席"}知道`;
}

function FactDetailDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useFactDetail(id);
  const causes: Record<string, string> = { event: "随故事发生变化", resolution: "相抵处理", revision: "已被新说法替代", retract: "已撤回" };
  return <Dialog open onClose={onClose} title="设定详情"><QueryState q={q}>{(d) => <div className="world-form">
    <blockquote className="world-fact-quote">{d.statement}</blockquote>
    {d.references ? <p className="world-muted">在故事里被提到 {d.references.count} 次{d.references.last_depth ? `，最近一次在第 ${String(d.references.last_depth)} 幕` : ""}。</p> : null}
    {d.revision_chain ? <section><h3>修订记录</h3>{d.revision_chain.length ? <ol className="world-history">{d.revision_chain.map((f) => <li key={f.id}><p>{f.statement}</p><small>{new Date(f.created_at).toLocaleDateString("zh-CN")}</small></li>)}</ol> : <p className="world-muted">暂无修订记录。</p>}</section> : null}
    {d.terminations ? <section><h3>生效记录</h3>{d.terminations.length ? <ul className="world-history">{d.terminations.map((t) => <li key={t.id}><p>{causes[t.cause] ?? "已变更"}{t.note ? ` · ${t.note}` : ""}</p><small>{t.act_id ? "从故事中的某一幕起生效" : "在整个世界中生效"}</small></li>)}</ul> : <p className="world-muted">设定持续生效。</p>}</section> : null}
  </div>}</QueryState></Dialog>;
}

export function FactsPanel({ worldId, query, asSeat, editable, showLayer = true }: {
  worldId: string; query: Record<string, string | undefined>; asSeat: AsSeat; editable: boolean; showLayer?: boolean;
}) {
  const [layer, setLayer] = useState<"" | "world" | "channel">("");
  const [search, setSearch] = useState("");
  const [visibility, setVisibility] = useState<"" | "common" | "secret">("");
  const [detail, setDetail] = useState<string | null>(null);
  const facts = useFacts(worldId, { ...query, layer: layer || undefined, q: search || undefined }, asSeat);
  const entities: Entity[] = useEntities(worldId).data ?? [];
  const names = new Map(entities.map((e) => [e.id, e.name]));
  const characters = entities.filter((e) => e.kind === "character" && e.status !== "archived");
  return <section className="world-section">
    <div className="toolbar world-filter">
      <div className="toolbar">{showLayer ? <Select aria-label="设定所属范围" value={layer} placeholder="全部范围" options={[{ value: "world", label: terms.layer.world }, { value: "channel", label: terms.layer.channel }]} onChange={setLayer} /> : null}
        <Select aria-label="设定的知情范围" value={visibility} placeholder="常识与秘密" options={[{ value: "common", label: "共同的常识" }, { value: "secret", label: "秘密" }]} onChange={setVisibility} /></div>
      <TextInput aria-label="搜索设定" value={search} onChange={setSearch} placeholder="搜索设定…" />
    </div>
    <QueryState q={facts}>{(fs) => {
      const visible = fs.filter((f) => !visibility || f.knowledge.scope === visibility);
      return visible.length ? <div className="world-facts"><p className="world-muted world-result-count">{visible.length} 条设定{query.effective ? " · 在当前平行线生效" : ""}</p>{visible.map((f) => <article className={`world-fact-card${f.effective === false || f.terminated_at_act ? " is-inactive" : ""}`} key={f.id}>
        <div className="world-fact-mark" aria-hidden>{f.knowledge.scope === "secret" ? "隐" : "知"}</div>
        <div className="world-fact-content"><div className="world-fact-meta">{showLayer ? <span className="world-kind">{f.layer === "world" ? "世界设定" : "此剧本设定"}</span> : null}<span>{knowsText(f, names, asSeat === "author")}</span>{f.effective === false || f.terminated_at_act ? <span>已失效</span> : null}</div>
          <p className="world-fact-statement">{f.statement}</p>
          {f.tags.length ? <div className="world-tags">{f.tags.map((t) => <span key={t}>{t}</span>)}</div> : null}
          <div className="world-fact-footer"><Button onClick={() => { setDetail(f.id); }}>查看详情 ↗</Button>{editable ? <details className="world-fact-edit"><summary>管理这条设定</summary><div className="world-fact-actions"><FactActions fact={f} characters={characters} /></div></details> : null}</div>
        </div>
      </article>)}</div> : <div className="empty-state world-empty"><h3>{search || layer || visibility ? "没有找到相符的设定" : "暂无设定"}</h3>{search || layer || visibility ? <p>请修改关键词或筛选条件。</p> : null}</div>;
    }}</QueryState>
    {detail ? <FactDetailDialog id={detail} onClose={() => { setDetail(null); }} /> : null}
  </section>;
}
