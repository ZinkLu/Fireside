import type { Entity, EntityKind, Fact } from "@fireside/api-client";
import { actDepthLabel, terms, type AsSeat } from "@fireside/domain";
import { Banner, Button, Field, TextArea, TextInput } from "@fireside/ui";
import { useId, useState } from "react";
import { useFacts, useGraph } from "../../entities/world";
import { useMediaUrl } from "../../shared/api/useMediaUrl";
import { QueryState } from "../../shared/ui/QueryState";
import { Icon } from "../../shared/ui/Icon";
import { errorText } from "../../shared/i18n/errors";
import { useAuthoring } from "../../features/authoring/context";
import { WikiContent } from "./WikiContent";
import { useWikiEditor } from "./useWikiEditor";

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
  editable?: boolean;
}

export function EntityWiki({ entity, entities, branchId, channelId, asSeat, layer, onSelect, editable }: EntityWikiProps) {
  const prefix = useId();
  const editor = useWikiEditor(entity);
  const draft = editable && asSeat === "author" ? editor.draft : null;
  const openAssistant = useAuthoring();
  const content = (text: string) => <WikiContent content={text} worldId={entity.world_id} entities={entities} onSelect={onSelect} />;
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
          {draft ? <Field label="名字"><TextInput autoFocus value={draft.name} onChange={(name) => { editor.change({ name }); }} disabled={editor.busy} /></Field> : <h3 id={`${prefix}-title`}>{entity.name}</h3>}
          {draft ? <h3 id={`${prefix}-title`} className="sr-only">编辑{entity.name}</h3> : null}
          <p className="entity-wiki-type">{terms.entityKind[entity.kind]}</p>
          {draft ? <Field label="别名" hint="多个称呼用顿号分隔"><TextInput value={draft.aliases} onChange={(aliases) => { editor.change({ aliases }); }} disabled={editor.busy} /></Field> : entity.aliases.length ? <div className="entity-wiki-aliases"><span>别名</span>{entity.aliases.map((alias, i) => <span key={`${alias}-${String(i)}`}>{alias}</span>)}</div> : null}
        </div>
        {draft ? <div className="entity-wiki-edit-actions"><Button disabled={editor.busy} onClick={editor.cancel}>取消编辑</Button><Button className="button-primary" disabled={!draft.name.trim() || editor.changedExternally || editor.archive.isPending} loading={editor.save.isPending} onClick={() => { editor.save.mutate(); }}>保存档案</Button></div> : editable && author ? <Button className="entity-wiki-edit" onClick={editor.begin}>{layer === "channel" ? "编辑基础档案" : "编辑档案"}</Button> : <span className="entity-wiki-readonly">只读</span>}
      </div>
      {draft ? <div className="entity-wiki-edit-description">
        {editor.restored && !editor.changedExternally ? <p className="entity-wiki-draft-note" role="status">已恢复上次未保存的修改。保存后才会生效；取消编辑会丢弃这些修改。</p> : null}
        {editor.changedExternally ? <Banner tone="warning">这份档案已被更新。当前草稿仍可复制；取消编辑后可查看最新内容。</Banner> : null}
        {editor.save.isError ? <Banner tone="danger">{errorText(editor.save.error)}</Banner> : null}
        <Field label="简介"><TextArea value={draft.summary} onChange={(summary) => { editor.change({ summary }); }} rows={4} disabled={editor.busy} /></Field>
        <p className="entity-wiki-field-note">关联同一世界的词条：<code>[[词条名]]</code>、<code>[[词条名|显示文字]]</code> 或 <code>[显示文字](wiki:词条ID)</code>。</p>
        <Button disabled={editor.busy || editor.changedExternally} onClick={() => { openAssistant({ surface: "drawer", worldId: entity.world_id, entityId: entity.id, mode: "edit", prompt: `请完善「${draft.name}」的词条，结合已有世界资料。当前草稿：\n简介：${draft.summary}\n角色档案：${JSON.stringify(draft.profile)}\n初始认知：${draft.beliefs}` }); }}>AI 完善词条</Button>
      </div> : entity.summary?.trim() ? <div className="entity-wiki-summary">{content(entity.summary)}</div> : <p className="entity-wiki-missing">暂无简介</p>}
      <nav className="entity-wiki-contents" aria-label={`${entity.name}档案目录`}>
        {entity.kind === "character" ? <a href={`#${prefix}-profile`}>人物设定</a> : null}
        <a href={`#${prefix}-relations`}>关系与状态<span>{graph.isSuccess ? relationships.length : "—"}</span></a>
        <a href={`#${prefix}-facts`}>相关设定<span>{facts.isSuccess ? relatedFacts.length : "—"}</span></a>
        {notes || draft && entity.kind === "character" ? <a href={`#${prefix}-notes`}>演法备注</a> : null}
      </nav>
    </header>
    <div className={`entity-wiki-body${relationships.length ? " has-relations" : ""}`}>
      <div className="entity-wiki-main">
        {entity.kind === "character" ? <section className="entity-wiki-section" id={`${prefix}-profile`}>
          <div className="entity-wiki-section-title"><h4>人物设定</h4>{!author && profile ? <span>当前角色</span> : null}</div>
          {hasProfile || draft ? <div className="entity-wiki-profile">
            {PROFILE_SECTIONS.map(([key, label]) => draft || profile?.[key]?.trim() ? <div key={key} className={`entity-wiki-profile-field entity-wiki-profile-${key}`}>{draft ? <Field label={label}><TextArea value={draft.profile[key] ?? ""} onChange={(value) => { editor.change({ profile: { ...draft.profile, [key]: value } }); }} disabled={editor.busy} rows={3} /></Field> : <><h5>{label}</h5>{content(profile?.[key] ?? "")}</>}</div> : null)}
            {draft ? <Field label="初始认知" hint="每行一条。这些信念可以与事实不同。"><TextArea value={draft.beliefs} onChange={(beliefs) => { editor.change({ beliefs }); }} disabled={editor.busy} /></Field> : profile?.initial_beliefs?.length ? <div className="entity-wiki-profile-field entity-wiki-beliefs"><h5>初始认知</h5><p className="entity-wiki-field-note">人物的信念，可能与事实不同。</p><ul>{profile.initial_beliefs.map((belief, i) => <li key={i}>{content(belief)}</li>)}</ul></div> : null}
          </div> : <p className="entity-wiki-missing">{author ? "尚未填写人物设定。" : "当前视角没有可见的人物设定。"}</p>}
        </section> : null}
        <section className="entity-wiki-section" id={`${prefix}-facts`}>
          <div className="entity-wiki-section-title"><h4>相关设定</h4><span>{layer === "channel" ? `当前${terms.branch}生效` : terms.layer.world}</span></div>
          <QueryState q={facts} loading="正在加载相关设定…">{() => relatedFacts.length ? <>
            <ol className="entity-wiki-facts">{(allFacts ? relatedFacts : relatedFacts.slice(0, 5)).map((fact) => <li key={fact.id}>
              <div className="entity-wiki-fact-meta">{author ? <span className={fact.layer === "channel" ? "entity-wiki-overlay-mark" : ""}>{fact.layer === "channel" ? "剧本设定" : "世界基础"}</span> : null}{typeof fact.born_depth === "number" ? <span>{actDepthLabel(fact.born_depth)}</span> : null}{author && fact.knowledge.scope === "secret" ? <span>部分人物知情</span> : null}</div>
              {content(fact.statement)}
              {fact.tags.length ? <div className="entity-wiki-tags">{fact.tags.map((tag) => <span key={tag}>{tag}</span>)}</div> : null}
            </li>)}</ol>
            {relatedFacts.length > 5 ? <Button className="entity-wiki-more" onClick={() => { setAllFacts(!allFacts); }} aria-expanded={allFacts}>{allFacts ? "收起设定" : `查看全部 ${String(relatedFacts.length)} 条设定`}</Button> : null}
          </> : <p className="entity-wiki-missing">暂无与{entity.name}相关的生效设定。</p>}</QueryState>
        </section>
        {notes || draft && entity.kind === "character" ? <section className="entity-wiki-section entity-wiki-notes" id={`${prefix}-notes`}><div className="entity-wiki-section-title"><h4>演法备注</h4><span>仅作者与驱动席可见</span></div>{draft ? <Field label="演法备注"><TextArea value={draft.profile.play_notes ?? ""} onChange={(play_notes) => { editor.change({ profile: { ...draft.profile, play_notes } }); }} disabled={editor.busy} /></Field> : content(notes ?? "")}</section> : null}
        {draft ? <div className="entity-wiki-edit-footer"><Button disabled={editor.busy || editor.changedExternally} loading={editor.archive.isPending} onClick={() => { editor.archive.mutate(); }}>收起不用</Button></div> : null}
      </div>
      <aside className={`entity-wiki-aside${relationships.length ? "" : " is-compact"}`} id={`${prefix}-relations`}>
        <div className="entity-wiki-section-title"><h4>关系与状态</h4><span>{graph.isSuccess ? relationships.length : "—"}</span></div>
        <QueryState q={graph} loading="正在加载关系…">{() => relationships.length ? <ul className="entity-wiki-relations">{relationships.map((edge) => <li key={edge.fact_id}>
          <div className="entity-wiki-relation-meta"><span>{PREDICATES[edge.predicate] ?? edge.predicate}</span>{edge.modality === "believed" ? <span>人物认知</span> : author && edge.layer === "channel" ? <span className="entity-wiki-overlay-mark">剧本设定</span> : null}</div>
          <div className="entity-wiki-relation-parties">{edge.subject === entity.id ? null : <>{entityLink(edge.subject)}<span className="entity-wiki-direction" role="img" aria-label="指向"><Icon name="arrow" size={12} /></span></>}{typeof edge.object === "string" ? entityLink(edge.object) : <strong>{edge.object.literal}</strong>}</div>
          {edge.qualifier ? content(edge.qualifier) : null}
        </li>)}</ul> : <p className="entity-wiki-missing">暂无关系或状态记录。</p>}</QueryState>
        {layer === "channel" ? <p className="entity-wiki-scope-note">档案来自世界；关系与设定按当前故事线展示。</p> : null}
      </aside>
    </div>
  </article>;
}
