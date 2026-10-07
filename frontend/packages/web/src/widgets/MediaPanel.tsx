import { uploadWithProgress, UploadFailure } from "../shared/api/upload";
import { ApiError } from "@fireside/api-client";
import type { Entity, MediaAsset, Page } from "@fireside/api-client";
import { AudioPlayer, Button, Dialog, Field, FilePicker, Select, TextArea, TextInput, Collapsible } from "@fireside/ui";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useEntities } from "../entities/world";
import { BindingsList } from "../features/mediaActions";
import { MediaPlacement } from "./MediaPlacement";
import { GeneratePanel } from "./GeneratePanel";
import { StylePresetsPanel } from "./StylePresetsPanel";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";

const PROV: Record<string, string> = { uploaded: "上传的", generated: "生成的", imported: "导入的", sample: "自带的" };
const ROLES = [
  ["portrait", "人物画像"], ["scene", "场景图"], ["cover", "封面"], ["bgm", "配乐"], ["ambience", "环境音"],
  ["sfx", "音效"], ["voice", "人声"], ["reference", "参考图"], ["other", "其他"],
].map(([value, label]) => ({ value, label }));
const sizeText = (bytes: number) => bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${String(Math.ceil(bytes / 1024))} KB`;

function MediaPreview({ asset, full = false }: { asset: MediaAsset; full?: boolean }) {
  const c = useClient();
  const [missing, setMissing] = useState(false);
  if (missing) return <div className="world-media-missing"><span>文件暂时无法读取</span><span>可在素材详情中打开原文件</span></div>;
  return asset.kind === "image" ? <img src={c.url(`/media/${asset.id}/content${full ? "?variant=medium" : "?variant=thumb"}`)} alt={asset.title || "世界素材"} loading="lazy" onError={() => { setMissing(true); }} /> : <div className="world-audio-preview"><span>音频</span>{full ? <AudioPlayer src={c.url(`/media/${asset.id}/content`)} label={asset.title || "素材试听"} onError={() => { setMissing(true); }} /> : <small>{asset.duration_ms ? `${String(Math.round(asset.duration_ms / 1000))} 秒` : "声音素材"}</small>}</div>;
}

function UploadDialog({ worldId, onClose }: { worldId: string; onClose: () => void }) {
  const c = useClient();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [role, setRole] = useState("other");
  const [license, setLicense] = useState("");
  const [progress, setProgress] = useState(0);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => { controller.current?.abort(); }, []);
  const upload = useAction(async (f: File) => {
    controller.current = new AbortController();
    try { return await uploadWithProgress<MediaAsset>(c, `/worlds/${worldId}/media`, f, { title: title.trim() || f.name.replace(/\.[^.]+$/, ""), role, license_note: license }, setProgress, controller.current.signal); }
    catch (error) { if (error instanceof UploadFailure) throw new ApiError({ code: error.code, status: error.status }); throw error; }
  }, {
    onError: (error) => error instanceof DOMException && error.name === "AbortError" ? true : undefined,
    invalidate: [["media", worldId]], successText: (a) => a.created === false ? "这份素材已经在库里了" : "素材已上传", onSuccess: onClose,
  });
  return <Dialog open onClose={() => { controller.current?.abort(); onClose(); }} title="上传素材" footer={<Button className="button-primary" disabled={!file} loading={upload.isPending} onClick={() => { if (file) upload.mutate(file); }}>上传素材</Button>}>
    <div className="world-form">{upload.isPending ? <div role="status"><label htmlFor="media-upload-progress">上传进度 {progress}%</label><progress id="media-upload-progress" max={100} value={progress} /></div> : null}<FilePicker label="选择图片或音频文件" value={file} hint={file ? sizeText(file.size) : "支持图片与音频"} accept="image/*,audio/*" disabled={upload.isPending} onChange={(next) => { setFile(next); if (next && !title) setTitle(next.name.replace(/\.[^.]+$/, "")); }} />
      <div className="form-grid"><Field label="素材标题"><TextInput value={title} onChange={setTitle} placeholder="输入素材标题" /></Field><Field label="用途"><Select value={role} options={ROLES} onChange={setRole} /></Field></div><Field label="来源与授权说明（选填）"><TextInput value={license} onChange={setLicense} placeholder="作者、来源或允许使用的范围" /></Field>
    </div>
  </Dialog>;
}

interface References { entity_avatar_ids: string[]; principal_ids: string[]; binding_ids: string[]; style_preset_ids: string[] }
function MediaDetail({ worldId, asset, entities, onClose }: { worldId: string; asset: MediaAsset; entities: Entity[]; onClose: () => void }) {
  const c = useClient();
  const [title, setTitle] = useState(asset.title);
  const [caption, setCaption] = useState(asset.caption ?? "");
  const [tags, setTags] = useState(asset.tags.join("、"));
  const [role, setRole] = useState<string>(asset.role);
  const [license, setLicense] = useState(asset.provenance.license_note ?? "");
  const [purging, setPurging] = useState(false);
  const refs = useQuery({ queryKey: ["mediaReferences", asset.id], queryFn: () => c.GET<References>(`/media/${asset.id}/references`) });
  const save = useAction(() => c.PATCH(`/media/${asset.id}`, { body: { title: title.trim(), caption, tags: tags.split(/[、,，\n]/).map((t) => t.trim()).filter(Boolean), role, license_note: license } }), { invalidate: [["media", worldId]], successText: "素材信息已保存", onSuccess: onClose });
  const remove = useAction(async (purge: boolean) => {
    await c.DELETE(`/media/${asset.id}`, { query: { purge } });
    return purge;
  }, { invalidate: [["media", worldId]], successText: (purged) => purged ? "素材已彻底删除" : "素材已归档，已有的使用记录会保留", onSuccess: onClose });
  const references = refs.data;
  const inUse = references ? [references.entity_avatar_ids, references.principal_ids, references.binding_ids, references.style_preset_ids].some((ids) => ids.length > 0) : true;
  return <Dialog open onClose={onClose} title={asset.title || "素材详情"} footer={<div className="toolbar"><Button loading={remove.isPending} onClick={() => { remove.mutate(false); }}>归档素材</Button><Button className="button-primary" loading={save.isPending} disabled={!title.trim()} onClick={() => { save.mutate(); }}>保存修改</Button></div>}>
    <div className="world-form"><div className="world-media-detail-preview"><MediaPreview asset={asset} full /></div><div className="world-meta"><span>{PROV[asset.provenance.kind]}</span><span>{sizeText(asset.size_bytes)}</span>{asset.width && asset.height ? <span>{asset.width} × {asset.height}</span> : null}<a href={c.url(`/media/${asset.id}/content`)} target="_blank" rel="noreferrer" aria-label="打开原文件（在新标签页打开）" title="在新标签页打开">打开原文件 <Icon name="arrow" size={14} style={{ transform: "rotate(-45deg)", verticalAlign: "middle" }} /></a></div>
      <div className="form-grid"><Field label="标题"><TextInput value={title} onChange={setTitle} /></Field><Field label="用途"><Select value={role} options={ROLES} onChange={setRole} /></Field></div><Field label="说明"><TextArea value={caption} onChange={setCaption} /></Field><Field label="标签" hint="用顿号分隔，方便下次寻找"><TextInput value={tags} onChange={setTags} placeholder="雨夜、旧城、黄铜" /></Field><Field label="来源与授权说明"><TextInput value={license} onChange={setLicense} /></Field>
      {asset.provenance.kind === "generated" ? <Collapsible className="world-origin" summary={<>生成时的描述与来源</>}><p>{asset.provenance.prompt_snapshot?.text ?? "未记录描述"}</p><small>{[asset.provenance.model, asset.provenance.prompt_snapshot?.style_preset_name].filter(Boolean).join(" · ")}</small></Collapsible> : null}
      <section className="world-media-binding"><h3>使用素材</h3><MediaPlacement worldId={worldId} asset={asset} entities={entities} /></section>
      {references ? <p className="world-muted">正在用于 {references.entity_avatar_ids.length} 份人物画像、{references.binding_ids.length} 处布景与声音、{references.style_preset_ids.length} 套画风参考{references.principal_ids.length ? `，以及 ${String(references.principal_ids.length)} 个个人头像` : ""}。</p> : refs.isError ? <p className="world-muted" role="alert">使用情况加载失败。<Button onClick={() => { void refs.refetch(); }}>重试</Button></p> : <p className="world-muted" role="status">正在加载素材使用情况…</p>}
      <Collapsible className="world-danger-zone" summary={<>彻底删除素材</>}><p>删除后无法恢复；仍在被使用的素材需要先从相应位置取下。</p>{purging ? <div className="toolbar"><Button onClick={() => { setPurging(false); }}>保留素材</Button><Button className="button-danger" disabled={inUse} loading={remove.isPending} onClick={() => { remove.mutate(true); }}>确认永久删除</Button></div> : <Button className="button-danger" disabled={inUse} disabledReason={refs.isError ? "请先重试加载素材使用情况" : !references ? "正在加载素材使用情况" : inUse ? "请先从使用位置取下素材" : undefined} onClick={() => { setPurging(true); }}>永久删除</Button>}</Collapsible>
    </div>
  </Dialog>;
}

export function MediaPanel({ worldId }: { worldId: string }) {
  const c = useClient();
  const [filter, setFilter] = useState<"" | "image" | "audio">("");
  const [search, setSearch] = useState("");
  const [uploading, setUploading] = useState(false);
  const [tool, setTool] = useState<"library" | "generate" | "styles">("library");
  const [detail, setDetail] = useState<MediaAsset | null>(null);
  const entities = (useEntities(worldId).data ?? []).filter((e) => e.status !== "archived");
  const q = useInfiniteQuery({ queryKey: ["media", worldId, "library", filter, search, c.options.asSeat ?? "author"], initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => c.GET<Page<MediaAsset>>(`/worlds/${worldId}/media`, { query: { status: "active", kind: filter || undefined, q: search || undefined, cursor: pageParam, limit: 30 } }), getNextPageParam: (page) => page.next_cursor ?? undefined });
  const items = q.data?.pages.flatMap((p) => p.items) ?? [];
  return <section className="world-section">
    <div className="section-heading"><div><h2>素材管理</h2></div><Button className="button-primary" onClick={() => { setUploading(true); }}><Icon name="upload" size={16} />上传素材</Button></div>
    <div className="world-media-tools"><div className="world-filter-chips">{([{ value: "library", label: "素材库" }, { value: "generate", label: "生成素材" }, { value: "styles", label: "世界画风" }] as const).map((item) => <Button key={item.value} aria-pressed={tool === item.value} onClick={() => { setTool(item.value); }}>{item.label}</Button>)}</div></div>
    {tool === "library" ? <><div className="toolbar world-filter"><Select aria-label="素材类型" value={filter} placeholder="全部素材" options={[{ value: "image", label: "图片" }, { value: "audio", label: "声音" }]} onChange={setFilter} /><TextInput aria-label="搜索素材" value={search} onChange={setSearch} placeholder="搜索标题、说明或标签…" /></div>
      <QueryState q={q}>{() => items.length ? <div className="world-media-grid">{items.map((m) => <article className="world-media-card" key={m.id}><Button type="button" className="world-media-preview" onClick={() => { setDetail(m); }} aria-label={`查看素材：${m.title || "未命名"}`}><MediaPreview asset={m} /></Button><div className="world-media-info"><div className="world-media-card-meta"><span>{ROLES.find((r) => r.value === m.role)?.label ?? "素材"}</span><span>{PROV[m.provenance.kind]}</span></div><h3><Button type="button" onClick={() => { setDetail(m); }}>{m.title || "未命名素材"}</Button></h3>{m.tags.length ? <p>{m.tags.slice(0, 3).join(" · ")}</p> : <p>{sizeText(m.size_bytes)}{m.width && m.height ? ` · ${String(m.width)} × ${String(m.height)}` : ""}</p>}</div></article>)}</div> : <div className="empty-state world-empty"><h3>{search || filter ? "没有找到相符的素材" : "暂无素材"}</h3>{search || filter ? <Button onClick={() => { setSearch(""); setFilter(""); }}>清除筛选</Button> : null}{!search && !filter ? <div className="toolbar"><Button onClick={() => { setUploading(true); }}>上传素材</Button><Button onClick={() => { setTool("generate"); }}>生成素材</Button></div> : null}</div>}</QueryState>
      {q.hasNextPage ? <div className="world-load-more"><Button loading={q.isFetchingNextPage} onClick={() => { void q.fetchNextPage(); }}>查看更多素材</Button></div> : null}<Collapsible className="panel world-bindings" summary={<>整个世界共用的布景与声音</>}><BindingsList worldId={worldId} target={`world:${worldId}`} label="世界默认素材" /></Collapsible>
    </> : null}
    {tool === "generate" ? <GeneratePanel worldId={worldId} entities={entities} /> : null}
    {tool === "styles" ? <StylePresetsPanel worldId={worldId} /> : null}
    {uploading ? <UploadDialog worldId={worldId} onClose={() => { setUploading(false); }} /> : null}
    {detail ? <MediaDetail key={detail.id} worldId={worldId} asset={detail} entities={entities} onClose={() => { setDetail(null); }} /> : null}
  </section>;
}
