// glossary-exception: 画风编辑器选择生成服务，允许出现模型显示名（06-glossary §7 例外 4）。
import type { ModelSpec, StylePreset } from "@fireside/api-client";
import { Button, Dialog, Field, MultiCheck, Select, TextArea, TextInput, Collapsible } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useStylePresets } from "../entities/stylePresets";
import { useMedia } from "../entities/world";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { Icon } from "../shared/ui/Icon";

function StyleEditor({ worldId, preset, onClose }: { worldId: string; preset: StylePreset | null; onClose: () => void }) {
  const c = useClient();
  const [name, setName] = useState(preset?.name ?? "");
  const [prefix, setPrefix] = useState(preset?.prompt_prefix ?? "");
  const [suffix, setSuffix] = useState(preset?.prompt_suffix ?? "");
  const [negative, setNegative] = useState(preset?.negative ?? "");
  const [model, setModel] = useState(preset?.model ?? "");
  const [references, setReferences] = useState(preset?.reference_asset_ids ?? []);
  const models = useQuery({ queryKey: ["mediaModels"], queryFn: () => c.GET<ModelSpec[]>("/media/models") });
  const assets = (useMedia(worldId).data ?? []).filter((a) => a.kind === "image");
  const save = useAction(() => {
    const body = { name: name.trim(), prompt_prefix: prefix, prompt_suffix: suffix, negative: negative || null, model: model || null, reference_asset_ids: references };
    return preset ? c.PATCH(`/style-presets/${preset.id}`, { body }) : c.POST(`/worlds/${worldId}/style-presets`, { body });
  }, { invalidate: [["stylePresets", worldId]], successText: preset ? "画风已更新" : "新画风已保存", onSuccess: onClose });
  return <Dialog open onClose={onClose} title={preset ? "编辑画风" : "新建画风"} footer={<Button className="button-primary" disabled={!name.trim()} loading={save.isPending} onClick={() => { save.mutate(); }}>保存画风</Button>}>
    <div className="world-form"><Field label="画风名称"><TextInput value={name} onChange={setName} placeholder="例如：水墨、胶片" /></Field><Field label="风格描述" hint="每次生成时，会放在具体描述之前。"><TextArea value={prefix} onChange={setPrefix} placeholder="低饱和水墨，柔和留白，中国水墨风格…" /></Field><Field label="补充描述" hint="放在具体描述之后，用来统一画面细节。"><TextArea value={suffix} onChange={setSuffix} placeholder="自然光线，纸张纹理，保持人物面部细节…" /></Field><Field label="避免出现的内容"><TextInput value={negative} onChange={setNegative} placeholder="例如：文字、水印、过于鲜艳的颜色" /></Field>
      <Collapsible className="world-origin" summary="生成偏好与参考图"><div className="world-form"><Field label="固定使用的模型" hint="留空时，沿用设置中的素材生成安排。"><Select value={model} placeholder="使用默认模型" options={(models.data ?? []).map((m) => ({ value: m.id, label: m.id }))} onChange={setModel} /></Field>{assets.length ? <Field group label="作为风格参考的图片"><MultiCheck options={assets.map((a) => ({ value: a.id, label: a.title || "未命名素材" }))} value={references} onChange={setReferences} /></Field> : <p className="world-muted">上传图片后，可以把它们选作画风参考。</p>}</div></Collapsible>
    </div>
  </Dialog>;
}

export function StylePresetsPanel({ worldId }: { worldId: string }) {
  const c = useClient();
  const q = useStylePresets(worldId);
  const keys = [["stylePresets", worldId]];
  const [editing, setEditing] = useState<StylePreset | "new" | null>(null);
  const [deleting, setDeleting] = useState<StylePreset | null>(null);
  const setDefault = useAction((id: string | null) => c.PUT(`/worlds/${worldId}/style-presets/default`, { body: { style_preset_id: id } }), { invalidate: keys, successText: "默认画风已更新" });
  const remove = useAction((id: string) => c.DELETE(`/style-presets/${id}`), { invalidate: keys, successText: "画风已删除，已有素材会保留", onSuccess: () => { setDeleting(null); } });
  return <section className="world-section"><div className="section-heading"><div><h3>画风管理</h3></div><Button onClick={() => { setEditing("new"); }}><Icon name="plus" size={16} />新建画风</Button></div>
    <QueryState q={q}>{(presets) => presets.length ? <div className="world-style-grid">{presets.map((p) => <article className={`world-style-card${p.is_default ? " is-default" : ""}`} key={p.id}><div className="world-style-content"><div className="toolbar"><h3>{p.name}</h3>{p.is_default ? <span className="world-kind">世界默认</span> : null}</div><p>{[p.prompt_prefix, p.prompt_suffix].filter(Boolean).join(" · ") || "暂无风格描述"}</p>{p.negative ? <small>避免：{p.negative}</small> : null}<div className="world-style-actions"><Button onClick={() => { setEditing(p); }}>编辑画风</Button><Button loading={setDefault.isPending && setDefault.variables === (p.is_default ? null : p.id)} disabled={setDefault.isPending} onClick={() => { setDefault.mutate(p.is_default ? null : p.id); }}>{p.is_default ? "取消默认" : "设为默认"}</Button><Button onClick={() => { setDeleting(p); }}>删除</Button></div></div></article>)}</div> : <div className="empty-state world-empty"><h3>暂无画风</h3><Button onClick={() => { setEditing("new"); }}>新建画风</Button></div>}</QueryState>
    {editing ? <StyleEditor key={editing === "new" ? "new" : editing.id} worldId={worldId} preset={editing === "new" ? null : editing} onClose={() => { setEditing(null); }} /> : null}
    <Dialog open={Boolean(deleting)} onClose={() => { setDeleting(null); }} title={`删除「${deleting?.name ?? ""}」？`} footer={<div className="toolbar"><Button onClick={() => { setDeleting(null); }}>保留画风</Button><Button className="button-danger" loading={remove.isPending} onClick={() => { if (deleting) remove.mutate(deleting.id); }}>删除画风</Button></div>}><p>之后生成素材时将不能再选用这套画风。已经生成的图片与声音会保留。</p></Dialog>
  </section>;
}
