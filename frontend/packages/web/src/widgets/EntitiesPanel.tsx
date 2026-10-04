import type { CharacterProfile, Entity, EntityKind } from "@fireside/api-client";
import { terms, type AsSeat } from "@fireside/domain";
import { useQuery } from "@tanstack/react-query";
import { Banner, Button, Dialog, Field, Select, TextArea, TextInput } from "@fireside/ui";
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { ClientContext, useClient, useGuestSession } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";
import { EntityWiki, EntityWikiAvatar } from "./wiki/EntityWiki";
import { useAuthoring } from "../features/authoring/context";
import { SelectionAuthoring } from "../features/authoring/SelectionAuthoring";
import "./wiki/entity-wiki.css";

const KINDS = Object.entries(terms.entityKind).map(([value, label]) => ({ value: value as EntityKind, label }));

function NewEntityForm({ worldId, onClose }: { worldId: string; onClose: () => void }) {
  const c = useClient();
  const openAssistant = useAuthoring();
  const [kind, setKind] = useState<EntityKind>("character");
  const [name, setName] = useState("");
  const [summary, setSummary] = useState("");
  const add = useAction(() => c.POST(`/worlds/${worldId}/entities`, { body: { kind, name: name.trim(), summary } }), {
    invalidate: [["entities", worldId], ["worlds"], ["world", worldId]], successText: "档案已创建", onSuccess: onClose,
  });
  return <Dialog open onClose={onClose} title="新建档案" footer={<Button className="button-primary" disabled={!name.trim()} loading={add.isPending} onClick={() => { add.mutate(); }}>创建档案</Button>}>
    <div className="authoring-editor-actions"><Button onClick={() => { openAssistant({ surface: "drawer", worldId, mode: "edit", prompt: name.trim() ? `请创建一个${terms.entityKind[kind]}词条：${name}。${summary}` : `请根据当前世界构思一个完整的${terms.entityKind[kind]}词条。` }); }}>AI 起草词条</Button></div>
    <div className="world-form"><Field label="类型"><Select value={kind} options={KINDS} onChange={setKind} /></Field><Field label="名字"><TextInput value={name} onChange={setName} placeholder="输入名称" autoFocus /></Field><Field label="简介"><TextArea value={summary} onChange={setSummary} placeholder="输入简介" rows={4} /></Field></div>
  </Dialog>;
}

type TextProfileField = "persona" | "voice" | "motivation" | "play_notes";
const PROFILE_FIELDS: [TextProfileField, string, string][] = [
  ["persona", "性格与习惯", "性格特征与行为习惯"], ["voice", "说话方式", "语气、口头禅与用词习惯"],
  ["motivation", "动机与目标", "目标、动机与顾虑"], ["play_notes", "演法备注", "仅驱动席可见的扮演提示"],
];

function EntityEditor({ entity, onClose }: { entity: Entity; onClose: () => void }) {
  const c = useClient();
  const openAssistant = useAuthoring();
  const [baseline] = useState(() => JSON.stringify(entity));
  const changedExternally = baseline !== JSON.stringify(entity);
  const [name, setName] = useState(entity.name);
  const [aliases, setAliases] = useState(entity.aliases.join("、"));
  const [summary, setSummary] = useState(entity.summary ?? "");
  const [profile, setProfile] = useState<CharacterProfile>(entity.profile ?? {});
  const [beliefs, setBeliefs] = useState((entity.profile?.initial_beliefs ?? []).join("\n"));
  const keys = [["entities", entity.world_id], ["worlds"], ["world", entity.world_id], ["graph", entity.world_id], ["eventGraph"]];
  const save = useAction(() => c.PATCH(`/entities/${entity.id}`, { body: {
    name: name.trim(), aliases: aliases.split(/[、,，\n]/).map((a) => a.trim()).filter(Boolean), summary,
    ...(entity.kind === "character" ? { profile: { ...profile, initial_beliefs: beliefs.split("\n").map((b) => b.trim()).filter(Boolean) } } : {}),
  } }), { invalidate: keys, successText: "档案已保存", onSuccess: onClose });
  const archive = useAction(() => c.DELETE(`/entities/${entity.id}`), { invalidate: keys, onSuccess: onClose, successText: "已收起，故事中已有的记录会保留" });
  return <Dialog open onClose={onClose} title={`${terms.entityKind[entity.kind]}档案 · ${entity.name}`} footer={<div className="toolbar"><Button disabled={changedExternally} loading={archive.isPending} onClick={() => { archive.mutate(); }}>收起不用</Button><Button className="button-primary" disabled={!name.trim() || changedExternally} loading={save.isPending} onClick={() => { save.mutate(); }}>保存档案</Button></div>}>
    {changedExternally ? <Banner tone="info" action={<Button onClick={onClose}>关闭并查看新档案</Button>}>这份档案已被更新。为避免覆盖新内容，请查看最新档案后再继续编辑；当前草稿仍可复制。</Banner> : null}
    <div className="authoring-editor-actions"><Button disabled={changedExternally} onClick={() => { openAssistant({ surface: "drawer", worldId: entity.world_id, entityId: entity.id, mode: "edit", prompt: `请完善「${name}」的词条，结合已有世界资料。当前编辑内容：\n简介：${summary}\n人物设定：${PROFILE_FIELDS.map(([key, label]) => `${label}：${profile[key] ?? ""}`).join("\n")}\n初始认知：${beliefs}` }); }}>AI 完善词条</Button><small className="authoring-hint">可选中文字，生成关联词条。</small></div>
    <SelectionAuthoring worldId={entity.world_id} entityId={entity.id}><div className="world-form"><div className="form-grid"><Field label="名字"><TextInput value={name} onChange={setName} /></Field><Field label="别名" hint="多个称呼用顿号分隔"><TextInput value={aliases} onChange={setAliases} /></Field></div><Field label="简介"><TextArea value={summary} onChange={setSummary} /></Field>
      {entity.kind === "character" ? <><div className="world-form-divider">人物设定</div><div className="form-grid">{PROFILE_FIELDS.map(([k, label, placeholder]) => <Field key={k} label={label}><TextArea value={profile[k] ?? ""} onChange={(v) => { setProfile({ ...profile, [k]: v }); }} placeholder={placeholder} /></Field>)}</div><Field label="初始认知" hint="每行一条。这些信念可以与事实不同。"><TextArea value={beliefs} onChange={setBeliefs} /></Field></> : null}
    </div></SelectionAuthoring>
  </Dialog>;
}

export interface EntitiesPanelProps {
  worldId: string;
  editable: boolean;
  branchId?: string | null;
  channelId?: string;
  asSeat?: AsSeat;
  layer?: "world" | "channel";
}

/** Keep author and character data in separate caches, including read-only world views. */
export function EntitiesPanel(props: EntitiesPanelProps) {
  const client = useClient();
  const guest = useGuestSession();
  const asSeat = guest?.seatId ?? props.asSeat ?? client.options.asSeat ?? "author";
  const scopedClient = useMemo(() => client.withAsSeat(guest?.seatId ?? (asSeat === "author" ? undefined : asSeat)), [client, asSeat, guest]);
  return <ClientContext value={scopedClient}><EntityIndex {...props} asSeat={asSeat} editable={props.editable && asSeat === "author"} /></ClientContext>;
}

function EntityIndex({ worldId, editable, branchId, channelId, asSeat = "author", layer = "world" }: EntitiesPanelProps) {
  const c = useClient();
  const openAssistant = useAuthoring();
  const q = useQuery({
    queryKey: ["entities", worldId, "wiki", asSeat],
    queryFn: () => c.GET<Entity[]>(`/worlds/${worldId}/entities`),
  });
  const [editing, setEditing] = useState<Entity | null>(null);
  const [creating, setCreating] = useState(false);
  const [params, setParams] = useSearchParams();
  const selectedId = params.get("entity");
  const setSelectedId = (id: string) => {
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set("entity", id);
      return next;
    }, { replace: true });
  };
  const [kind, setKind] = useState<EntityKind | "">("");
  const [search, setSearch] = useState("");
  const selectRelated = (id: string) => { setKind(""); setSearch(""); setSelectedId(id); };
  const activeEntities = (q.data ?? []).filter((e) => e.status !== "archived");
  return <section className="entity-wiki" aria-label="人物与事物 Wiki">
    <div className="entity-wiki-heading"><div><h2>人物与事物</h2><span>{activeEntities.length} 份档案</span></div>{editable ? <div className="toolbar"><Button onClick={() => { openAssistant({ worldId, mode: "edit", prompt: "请根据当前世界资料生成一个完整的新词条，补充背景与关联设定。" }); }}>AI 起草词条</Button><Button className="button-primary" onClick={() => { setCreating(true); }}><Icon name="plus" size={16} />新建档案</Button></div> : null}</div>
    <div className="entity-wiki-filters">
      <div className="entity-wiki-kinds" role="group" aria-label="按档案类型筛选"><Button aria-pressed={!kind} onClick={() => { setKind(""); }}>全部 <span>{activeEntities.length}</span></Button>{KINDS.map((k) => <Button key={k.value} aria-pressed={kind === k.value} onClick={() => { setKind(k.value); }}>{k.label}<span>{activeEntities.filter((e) => e.kind === k.value).length}</span></Button>)}</div>
      <TextInput aria-label="搜索人物与事物" value={search} onChange={setSearch} placeholder="搜索名字、别名或简介" />
    </div>
    <QueryState q={q} loading="正在加载档案…">{() => {
      const needle = search.trim().toLocaleLowerCase();
      const visible = activeEntities.filter((e) => (!kind || e.kind === kind) && `${e.name} ${e.aliases.join(" ")} ${e.summary ?? ""}`.toLocaleLowerCase().includes(needle));
      const selected = visible.find((e) => e.id === selectedId) ?? visible.at(0);
      return selected ? <div className="entity-wiki-layout">
        <nav className="entity-wiki-index" aria-label="档案索引">
          <div className="entity-wiki-index-label"><span>档案索引</span><span>{visible.length}</span></div>
          <ul>{visible.map((entity) => <li key={entity.id}><Button type="button" aria-current={selected.id === entity.id ? "true" : undefined} onClick={() => { setSelectedId(entity.id); }}>
            <EntityWikiAvatar entity={entity} />
            <span className="entity-wiki-index-copy"><span><strong>{entity.name}</strong><small>{terms.entityKind[entity.kind]}</small></span><span className="entity-wiki-index-summary">{(entity.summary?.trim() ?? "") || entity.aliases.join("、") || "暂无简介"}</span></span>
            <Icon className="entity-wiki-index-arrow" name="chevron" size={15} />
          </Button></li>)}</ul>
        </nav>
        <SelectionAuthoring key={selected.id} worldId={worldId} entityId={selected.id} enabled={editable}><EntityWiki key={selected.id} entity={selected} entities={activeEntities} branchId={branchId} channelId={channelId} asSeat={asSeat} layer={layer} onSelect={selectRelated} onEdit={editable ? () => { setEditing(selected); } : undefined} /></SelectionAuthoring>
      </div> : <div className="entity-wiki-empty"><h3>{search || kind ? "没有找到相符的档案" : "暂无人物或事物"}</h3>{search || kind ? <><p>试试其他关键词或档案类型。</p><Button onClick={() => { setSearch(""); setKind(""); }}>清除筛选</Button></> : editable ? <Button onClick={() => { setCreating(true); }}>新建档案</Button> : null}</div>;
    }}</QueryState>
    {creating && editable ? <NewEntityForm worldId={worldId} onClose={() => { setCreating(false); }} /> : null}
    {editing && editable ? <EntityEditor key={editing.id} entity={q.data?.find((item) => item.id === editing.id) ?? editing} onClose={() => { setEditing(null); }} /> : null}
  </section>;
}
