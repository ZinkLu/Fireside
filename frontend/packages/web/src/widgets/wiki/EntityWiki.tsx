import type { Entity, EntityKind, Fact } from "@fireside/api-client";
import { actDepthLabel, terms, type AsSeat } from "@fireside/domain";
import { Button } from "@fireside/ui";
import { useId, useState } from "react";
import { useFacts, useGraph } from "../../entities/world";
import { useMediaUrl } from "../../shared/api/useMediaUrl";
import { QueryState } from "../../shared/ui/QueryState";
import { Icon } from "../../shared/ui/Icon";

const MARKS: Record<EntityKind, string> = { character: "人", place: "地", item: "物", faction: "群", concept: "念" };
const PREDICATES: Record<string, string> = {
  located_in: "位于", status_is: "状态", owns: "拥有", related_to: "关联", knows: "知道", believes: "相信", wants: "想要",
  hostile_to: "敌对", allied_with: "结盟", member_of: "属于", has_trait: "特质", owes: "欠", holds: "持有",
};
const PROFILE_SECTIONS = [
  ["persona", "性格与习惯"], ["motivation", "动机与目标"], ["voice", "说话方式"],
] as const;

export function EntityWikiAvatar({ entity, portrait = false }: { entity: Entity; portrait?: boolean }) {
  const media = useMediaUrl(entity.avatar_ref ? `/media/${entity.avatar_ref}/content` : null, true, { variant: portrait ? "medium" : "thumb" });
  const [failedUrl, setFailedUrl] = useState<string | undefined>();
  return <span className={`entity-wiki-avatar${portrait ? " entity-wiki-portrait" : ""}`} aria-hidden="true">
    {media.url && media.url !== failedUrl ? <img src={media.url} alt="" loading="lazy" onError={() => { setFailedUrl(media.url); }} /> : <span>{entity.name.slice(0, 1) || MARKS[entity.kind]}</span>}
  </span>;
}

function relatesTo(fact: Fact, entity: Entity) {
  if (fact.structured?.subject === entity.id || fact.structured?.object === entity.id) return true;
  const statement = fact.statement.toLocaleLowerCase();
  return [entity.name, ...entity.aliases].some((name) => name.trim().length > 1 && statement.includes(name.toLocaleLowerCase()));
}

interface EntityWikiProps {
  entity: Entity;
  entities: Entity[];
  branchId?: string | null;
  channelId?: string;
  asSeat: AsSeat;
  layer: "world" | "channel";
  onSelect: (id: string) => void;
  onEdit?: () => void;
}

export function EntityWiki({ entity, entities, branchId, channelId, asSeat, layer, onSelect, onEdit }: EntityWikiProps) {
  const prefix = useId();
  const [allFacts, setAllFacts] = useState(false);
  const graph = useGraph(entity.world_id, layer === "channel" ? branchId ?? null : null, asSeat);
  const facts = useFacts(entity.world_id, layer === "channel"
    ? { branch: branchId ?? undefined, channel: channelId, effective: "true" }
    : { layer: "world", effective: "true" }, asSeat);
  const relatedFacts = (facts.data ?? []).filter((fact) => relatesTo(fact, entity));
  const relationships = (graph.data?.state_edges ?? []).filter((edge) => (edge.end === null || edge.end === undefined) && (edge.subject === entity.id || edge.object === entity.id));
  const profile = entity.kind === "character" ? entity.profile : null;
  const hasProfile = PROFILE_SECTIONS.some(([key]) => profile?.[key]?.trim()) || Boolean(profile?.initial_beliefs?.length);
  const notes = asSeat === "author" ? profile?.play_notes?.trim() : undefined;
  const author = asSeat === "author";
  const names = new Map(entities.map((item) => [item.id, item.name]));
  const entityLink = (id: string) => {
    const target = entities.find((item) => item.id === id);
    const name = names.get(id) ?? graph.data?.nodes.find((node) => node.id === id)?.name ?? "已收起的档案";
    return target && target.id !== entity.id ? <Button type="button" className="entity-wiki-text-link" onClick={() => { onSelect(id); }}>{name}</Button> : <strong>{name}</strong>;
  };
  return <article className="entity-wiki-article" aria-labelledby={`${prefix}-title`}>
    <header className="entity-wiki-hero">
      <div className="entity-wiki-hero-main">
        {entity.avatar_ref ? <EntityWikiAvatar entity={entity} portrait /> : null}
        <div className="entity-wiki-identity">
          <h3 id={`${prefix}-title`}>{entity.name}</h3>
          <p className="entity-wiki-type">{terms.entityKind[entity.kind]}</p>
          {entity.aliases.length ? <div className="entity-wiki-aliases"><span>别名</span>{entity.aliases.map((alias, i) => <span key={`${alias}-${String(i)}`}>{alias}</span>)}</div> : null}
        </div>
        {onEdit ? <Button className="entity-wiki-edit" onClick={onEdit}>{layer === "channel" ? "编辑基础档案" : "编辑档案"}</Button> : <span className="entity-wiki-readonly">只读</span>}
      </div>
      {entity.summary?.trim() ? <p className="entity-wiki-summary">{entity.summary}</p> : <p className="entity-wiki-missing">暂无简介</p>}
      <nav className="entity-wiki-contents" aria-label={`${entity.name}档案目录`}>
        {entity.kind === "character" ? <a href={`#${prefix}-profile`}>人物设定</a> : null}
        <a href={`#${prefix}-relations`}>关系与状态<span>{graph.isSuccess ? relationships.length : "—"}</span></a>
        <a href={`#${prefix}-facts`}>相关设定<span>{facts.isSuccess ? relatedFacts.length : "—"}</span></a>
        {notes ? <a href={`#${prefix}-notes`}>演法备注</a> : null}
      </nav>
    </header>
    <div className="entity-wiki-body">
      <div className="entity-wiki-main">
        {entity.kind === "character" ? <section className="entity-wiki-section" id={`${prefix}-profile`}>
          <div className="entity-wiki-section-title"><h4>人物设定</h4>{!author && profile ? <span>当前角色</span> : null}</div>
          {hasProfile ? <div className="entity-wiki-profile">
            {PROFILE_SECTIONS.map(([key, label]) => profile?.[key]?.trim() ? <div key={key} className={`entity-wiki-profile-field entity-wiki-profile-${key}`}><h5>{label}</h5><p>{profile[key]}</p></div> : null)}
            {profile?.initial_beliefs?.length ? <div className="entity-wiki-profile-field entity-wiki-beliefs"><h5>初始认知</h5><p className="entity-wiki-field-note">人物的信念，可能与事实不同。</p><ul>{profile.initial_beliefs.map((belief, i) => <li key={i}>{belief}</li>)}</ul></div> : null}
          </div> : <p className="entity-wiki-missing">{author ? "尚未填写人物设定。" : "当前视角没有可见的人物设定。"}</p>}
        </section> : null}
        <section className="entity-wiki-section" id={`${prefix}-facts`}>
          <div className="entity-wiki-section-title"><h4>相关设定</h4><span>{layer === "channel" ? `当前${terms.branch}生效` : terms.layer.world}</span></div>
          <QueryState q={facts} loading="正在加载相关设定…">{() => relatedFacts.length ? <>
            <ol className="entity-wiki-facts">{(allFacts ? relatedFacts : relatedFacts.slice(0, 5)).map((fact) => <li key={fact.id}>
              <div className="entity-wiki-fact-meta">{author ? <span className={fact.layer === "channel" ? "entity-wiki-overlay-mark" : ""}>{fact.layer === "channel" ? "剧本设定" : "世界基础"}</span> : null}{typeof fact.born_depth === "number" ? <span>{actDepthLabel(fact.born_depth)}</span> : null}{author && fact.knowledge.scope === "secret" ? <span>部分人物知情</span> : null}</div>
              <p>{fact.statement}</p>
              {fact.tags.length ? <div className="entity-wiki-tags">{fact.tags.map((tag) => <span key={tag}>{tag}</span>)}</div> : null}
            </li>)}</ol>
            {relatedFacts.length > 5 ? <Button className="entity-wiki-more" onClick={() => { setAllFacts(!allFacts); }} aria-expanded={allFacts}>{allFacts ? "收起设定" : `查看全部 ${String(relatedFacts.length)} 条设定`}</Button> : null}
          </> : <p className="entity-wiki-missing">暂无与{entity.name}相关的生效设定。</p>}</QueryState>
        </section>
        {notes ? <section className="entity-wiki-section entity-wiki-notes" id={`${prefix}-notes`}><div className="entity-wiki-section-title"><h4>演法备注</h4><span>仅作者与驱动席可见</span></div><p>{notes}</p></section> : null}
      </div>
      <aside className="entity-wiki-aside" id={`${prefix}-relations`}>
        <div className="entity-wiki-section-title"><h4>关系与状态</h4><span>{graph.isSuccess ? relationships.length : "—"}</span></div>
        <QueryState q={graph} loading="正在加载关系…">{() => relationships.length ? <ul className="entity-wiki-relations">{relationships.map((edge) => <li key={edge.fact_id}>
          <div className="entity-wiki-relation-meta"><span>{PREDICATES[edge.predicate] ?? edge.predicate}</span>{edge.modality === "believed" ? <span>人物认知</span> : author && edge.layer === "channel" ? <span className="entity-wiki-overlay-mark">剧本设定</span> : null}</div>
          <div className="entity-wiki-relation-parties">{edge.subject === entity.id ? null : <>{entityLink(edge.subject)}<span className="entity-wiki-direction" role="img" aria-label="指向"><Icon name="arrow" size={12} /></span></>}{typeof edge.object === "string" ? entityLink(edge.object) : <strong>{edge.object.literal}</strong>}</div>
          {edge.qualifier ? <p>{edge.qualifier}</p> : null}
        </li>)}</ul> : <p className="entity-wiki-missing">暂无关系或状态记录。</p>}</QueryState>
        {layer === "channel" ? <p className="entity-wiki-scope-note">档案来自世界；关系与设定按当前故事线展示。</p> : null}
      </aside>
    </div>
  </article>;
}
