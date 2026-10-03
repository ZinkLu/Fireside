import type { CharacterProfile, Entity, EntityKind } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Dialog, Field, Select, TextArea, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useEntities } from "../entities/world";
import { useClient } from "../shared/api/client";
import { useMediaUrl } from "../shared/api/useMediaUrl";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";

const KINDS = Object.entries(terms.entityKind).map(([value, label]) => ({ value: value as EntityKind, label }));
const MARKS: Record<EntityKind, string> = { character: "人", place: "地", item: "物", faction: "群", concept: "念" };

function NewEntityForm({ worldId, onClose }: { worldId: string; onClose: () => void }) {
  const c = useClient();
  const [kind, setKind] = useState<EntityKind>("character");
  const [name, setName] = useState("");
  const [summary, setSummary] = useState("");
  const add = useAction(() => c.POST(`/worlds/${worldId}/entities`, { body: { kind, name: name.trim(), summary } }), {
    invalidate: [["entities", worldId], ["worlds"], ["world", worldId]], successText: "档案已创建", onSuccess: onClose,
  });
  return <Dialog open onClose={onClose} title="新建档案" footer={<Button className="button-primary" disabled={!name.trim()} loading={add.isPending} onClick={() => { add.mutate(); }}>创建档案</Button>}>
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
  const [name, setName] = useState(entity.name);
  const [aliases, setAliases] = useState(entity.aliases.join("、"));
  const [summary, setSummary] = useState(entity.summary ?? "");
  const [profile, setProfile] = useState<CharacterProfile>(entity.profile ?? {});
  const [beliefs, setBeliefs] = useState((entity.profile?.initial_beliefs ?? []).join("\n"));
  const keys = [["entities", entity.world_id], ["worlds"], ["world", entity.world_id], ["graph", entity.world_id]];
  const save = useAction(() => c.PATCH(`/entities/${entity.id}`, { body: {
    name: name.trim(), aliases: aliases.split(/[、,，\n]/).map((a) => a.trim()).filter(Boolean), summary,
    ...(entity.kind === "character" ? { profile: { ...profile, initial_beliefs: beliefs.split("\n").map((b) => b.trim()).filter(Boolean) } } : {}),
  } }), { invalidate: keys, successText: "档案已保存", onSuccess: onClose });
  const archive = useAction(() => c.DELETE(`/entities/${entity.id}`), { invalidate: keys, onSuccess: onClose, successText: "已收起，故事中已有的记录会保留" });
  return <Dialog open onClose={onClose} title={`${terms.entityKind[entity.kind]}档案 · ${entity.name}`} footer={<div className="toolbar"><Button loading={archive.isPending} onClick={() => { archive.mutate(); }}>收起不用</Button><Button className="button-primary" disabled={!name.trim()} loading={save.isPending} onClick={() => { save.mutate(); }}>保存档案</Button></div>}>
    <div className="world-form"><div className="form-grid"><Field label="名字"><TextInput value={name} onChange={setName} /></Field><Field label="别名" hint="多个称呼用顿号分隔"><TextInput value={aliases} onChange={setAliases} /></Field></div><Field label="简介"><TextArea value={summary} onChange={setSummary} /></Field>
      {entity.kind === "character" ? <><div className="world-form-divider">人物设定</div><div className="form-grid">{PROFILE_FIELDS.map(([k, label, placeholder]) => <Field key={k} label={label}><TextArea value={profile[k] ?? ""} onChange={(v) => { setProfile({ ...profile, [k]: v }); }} placeholder={placeholder} /></Field>)}</div><Field label="初始认知" hint="每行一条。这些信念可以与事实不同。"><TextArea value={beliefs} onChange={setBeliefs} /></Field></> : null}
    </div>
  </Dialog>;
}

function EntityAvatar({ entity }: { entity: Entity }) {
  const media = useMediaUrl(entity.avatar_ref ? `/media/${entity.avatar_ref}/content` : null, true, { variant: "thumb" });
  return media.url ? <img src={media.url} alt="" loading="lazy" /> : <span>{entity.name.slice(0, 1) || MARKS[entity.kind]}</span>;
}

export function EntitiesPanel({ worldId, editable }: { worldId: string; editable: boolean }) {
  const q = useEntities(worldId);
  const [open, setOpen] = useState<Entity | null>(null);
  const [creating, setCreating] = useState(false);
  const [kind, setKind] = useState<EntityKind | "">("");
  const [search, setSearch] = useState("");
  return <section className="world-section">
    <div className="section-heading"><div><h2>人物与事物</h2></div>{editable ? <Button className="button-primary" onClick={() => { setCreating(true); }}>＋ 添加人物或事物</Button> : null}</div>
    <div className="toolbar world-filter"><div className="world-filter-chips"><Button aria-pressed={!kind} onClick={() => { setKind(""); }}>全部</Button>{KINDS.map((k) => <Button key={k.value} aria-pressed={kind === k.value} onClick={() => { setKind(k.value); }}>{k.label}</Button>)}</div><TextInput aria-label="搜索人物与事物" value={search} onChange={setSearch} placeholder="搜索名字、别名或简介…" /></div>
    <QueryState q={q}>{(es) => {
      const visible = es.filter((e) => e.status !== "archived" && (!kind || e.kind === kind) && `${e.name} ${e.aliases.join(" ")} ${e.summary ?? ""}`.toLocaleLowerCase().includes(search.toLocaleLowerCase()));
      return visible.length ? <div className="world-entity-grid">{visible.map((e) => <article className="world-entity-card" key={e.id}>
        <div className="world-entity-top"><div className={`world-entity-avatar kind-${e.kind}`}><EntityAvatar entity={e} /></div><span className="world-kind">{terms.entityKind[e.kind]}</span></div>
        <h3>{e.name}</h3><p>{e.summary?.trim() ? e.summary : "暂无简介"}</p>
        <footer><span>{e.aliases.length ? `别名：${e.aliases.slice(0, 2).join("、")}` : e.kind === "character" ? "人物档案" : "世界档案"}</span>{editable ? <Button onClick={() => { setOpen(e); }} aria-label={`打开${e.name}的档案`}>查看档案 <span aria-hidden>↗</span></Button> : null}</footer>
      </article>)}</div> : <div className="empty-state world-empty"><h3>{search || kind ? "没有找到相符的档案" : "暂无人物或事物"}</h3>{search || kind ? <p>请修改关键词或分类。</p> : null}{!search && !kind && editable ? <Button onClick={() => { setCreating(true); }}>添加档案</Button> : null}</div>;
    }}</QueryState>
    {creating ? <NewEntityForm worldId={worldId} onClose={() => { setCreating(false); }} /> : null}
    {open ? <EntityEditor key={open.id} entity={open} onClose={() => { setOpen(null); }} /> : null}
  </section>;
}
