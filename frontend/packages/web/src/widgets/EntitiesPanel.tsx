import type { Entity, EntityKind } from "@fireside/api-client";
import { terms, type AsSeat } from "@fireside/domain";
import { useQuery } from "@tanstack/react-query";
import { Button, Dialog, Field, Select, TextArea, TextInput } from "@fireside/ui";
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { ClientContext, useClient, useGuestSession } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";
import { SearchField } from "../shared/ui/SearchField";
import { EntityWiki, EntityWikiAvatar } from "./wiki/EntityWiki";
import { useWikiDraftIds } from "./wiki/wikiDrafts";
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
    <div className="authoring-editor-actions"><Button onClick={() => { onClose(); openAssistant({ surface: "drawer", worldId, mode: "edit", prompt: name.trim() ? `请创建一个${terms.entityKind[kind]}词条：${name}。${summary}` : `请根据当前世界构思一个完整的${terms.entityKind[kind]}词条。` }); }}>AI 起草词条</Button></div>
    <div className="world-form"><Field label="类型"><Select value={kind} options={KINDS} onChange={setKind} /></Field><Field label="名字"><TextInput value={name} onChange={setName} placeholder="输入名称" autoFocus /></Field><Field label="简介"><TextArea value={summary} onChange={setSummary} placeholder="输入简介" rows={4} /></Field></div>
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
  const drafts = useWikiDraftIds(worldId);
  const unsaved = (entity: Entity) => editable && drafts.has(entity.id);
  const selectRelated = (id: string) => { setKind(""); setSearch(""); setSelectedId(id); };
  const activeEntities = (q.data ?? []).filter((e) => e.status !== "archived");
  const needle = search.trim().toLocaleLowerCase();
  const visible = activeEntities.filter((e) => (!kind || e.kind === kind) && `${e.name} ${e.aliases.join(" ")} ${e.summary ?? ""}`.toLocaleLowerCase().includes(needle));
  const selected = visible.find((e) => e.id === selectedId) ?? visible.at(0);
  return <section className="entity-wiki" aria-label="人物与事物">
    <h2 className="sr-only">人物与事物</h2>
    <div className="entity-wiki-toolbar"><SearchField className="entity-wiki-search" value={search} onChange={setSearch} label="搜索人物与事物" placeholder="搜索名字、别名或简介" />{editable ? <div className="toolbar"><Button className="entity-wiki-ai-create" onClick={() => { openAssistant({ worldId, mode: "edit", prompt: "请根据当前世界资料生成一个完整的新词条，补充背景与关联设定。" }); }}>AI 起草词条</Button><Button className="button-primary" onClick={() => { setCreating(true); }}><Icon name="plus" size={16} />新建档案</Button></div> : null}</div>
    <div className="entity-wiki-filters">
      <div className="entity-wiki-kinds" role="group" aria-label="按档案类型筛选"><Button aria-pressed={!kind} onClick={() => { setKind(""); }}>全部 <span>{activeEntities.length}</span></Button>{KINDS.map((k) => <Button key={k.value} aria-pressed={kind === k.value} onClick={() => { setKind(k.value); }}>{k.label}<span>{activeEntities.filter((e) => e.kind === k.value).length}</span></Button>)}</div>
    </div>
    <div className="entity-wiki-mobile-controls">
      <Select aria-label="当前档案" value={selected?.id ?? ""} options={visible.map((entity) => ({ value: entity.id, label: unsaved(entity) ? `${entity.name}（未保存）` : entity.name }))} placeholder={selected ? undefined : q.isPending ? "正在加载档案…" : "没有相符的档案"} disabled={!selected} onChange={setSelectedId} />
      <Select<EntityKind | ""> aria-label="档案类型" value={kind} options={[{ value: "", label: `全部类型（${String(activeEntities.length)}）` }, ...KINDS.map((k) => ({ value: k.value, label: `${k.label}（${String(activeEntities.filter((entity) => entity.kind === k.value).length)}）` }))]} onChange={setKind} />
    </div>
    <QueryState q={q} loading="正在加载档案…">{() => {
      return selected ? <div className="entity-wiki-layout">
        <nav className="entity-wiki-index" aria-label="档案索引">
          <ul>{visible.map((entity) => <li key={entity.id}><Button type="button" aria-current={selected.id === entity.id ? "true" : undefined} onClick={() => { setSelectedId(entity.id); }}>
            <EntityWikiAvatar entity={entity} />
            <span className="entity-wiki-index-copy"><span><strong>{entity.name}</strong>{unsaved(entity) ? <span className="entity-wiki-draft-mark">未保存</span> : null}<small>{terms.entityKind[entity.kind]}</small></span><span className="entity-wiki-index-summary">{(entity.summary?.trim() ?? "") || entity.aliases.join("、") || "暂无简介"}</span></span>
            <Icon className="entity-wiki-index-arrow" name="chevron" size={15} />
          </Button></li>)}</ul>
        </nav>
        <SelectionAuthoring key={selected.id} worldId={worldId} entityId={selected.id} enabled={editable}><EntityWiki key={selected.id} entity={selected} entities={activeEntities} branchId={branchId} channelId={channelId} asSeat={asSeat} layer={layer} onSelect={selectRelated} editable={editable} /></SelectionAuthoring>
      </div> : <div className="entity-wiki-empty"><h3>{search || kind ? "没有找到相符的档案" : "暂无人物或事物"}</h3>{search || kind ? <><p>试试其他关键词或档案类型。</p><Button onClick={() => { setSearch(""); setKind(""); }}>清除筛选</Button></> : editable ? <Button onClick={() => { setCreating(true); }}>新建档案</Button> : null}</div>;
    }}</QueryState>
    {creating && editable ? <NewEntityForm worldId={worldId} onClose={() => { setCreating(false); }} /> : null}
  </section>;
}
