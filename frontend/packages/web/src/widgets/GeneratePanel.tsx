import type { Entity, GenerationJob, MediaPurpose, MediaQuote, Page, PromptDraft } from "@fireside/api-client";
import { Banner, Button, Field, Select, TextArea, TextInput, Collapsible } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { useMoney } from "../entities/money";
import { usePolicy } from "../entities/settings";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { useStylePresets } from "../entities/stylePresets";
import { QueryState } from "../shared/ui/QueryState";
import { ExternalLink } from "../shared/ui/ExternalLink";
import { errorText } from "../shared/i18n/errors";
import { globalSettingsPath } from "../shared/modules";

const PURPOSES: { value: MediaPurpose; label: string }[] = [
  { value: "portrait", label: "人物画像" }, { value: "scene", label: "场景图" }, { value: "cover", label: "故事封面" },
  { value: "bgm", label: "配乐" }, { value: "ambience", label: "环境音" }, { value: "sfx", label: "音效" }, { value: "voice", label: "人声" },
];
const STATUS: Record<string, string> = { queued: "排队中", running: "正在生成", succeeded: "已保存到素材库", failed: "生成未完成", cancelled: "已停止" };

function Generations({ worldId }: { worldId: string }) {
  const c = useClient();
  const q = useQuery({ queryKey: ["generations", worldId], queryFn: () => c.GET<Page<GenerationJob>>(`/worlds/${worldId}/media/generations`, { query: { limit: 20 } }), refetchInterval: (query) => query.state.data?.items.some((j) => j.status === "queued" || j.status === "running") ? 2000 : false });
  const cancel = useAction((id: string) => c.POST(`/media/generations/${id}/cancel`), { invalidate: [["generations", worldId]], successText: "已请求停止生成" });
  const qc = useQueryClient();
  const doneIds = (q.data?.items ?? []).filter((j) => j.status === "succeeded").map((j) => j.id).join(",");
  useEffect(() => { if (doneIds) void qc.invalidateQueries({ queryKey: ["media", worldId] }); }, [doneIds, qc, worldId]);
  return <QueryState q={q}>{(data) => data.items.length ? <div className="world-generation-history">{data.items.map((j) => <article className="world-generation-row" key={j.id}><span className={`world-job-dot status-${j.status}`} aria-hidden /><div><div className="world-generation-meta"><strong>{PURPOSES.find((p) => p.value === j.purpose)?.label ?? "素材"}</strong><span>{STATUS[j.status]}{j.status === "running" ? ` · 已完成 ${String(j.progress.done)} / ${String(j.progress.total)}` : ""}</span></div><p>{j.prompt.text}</p>{j.error ? <small role="status">{j.error.reason === "content_policy" ? "生成服务未接受这段描述，修改后再试一次。" : j.error.message ?? "请检查素材生成服务，再重试。"}</small> : null}{j.output_asset_ids.length ? <div className="world-generation-results">{j.output_asset_ids.map((id, i) => <ExternalLink key={id} href={c.url(`/media/${id}/content`)}>查看结果 {i + 1}</ExternalLink>)}</div> : null}</div>{j.status === "queued" || j.status === "running" ? <Button loading={cancel.isPending && cancel.variables === j.id} onClick={() => { cancel.mutate(j.id); }}>停止</Button> : null}</article>)}</div> : <p className="world-muted">暂无生成记录。</p>}</QueryState>;
}

export function GeneratePanel({ worldId, entities }: { worldId: string; entities: Entity[] }) {
  const c = useClient();
  const { money } = useMoney();
  const policy = usePolicy().data as { media?: { generation_enabled?: boolean } } | undefined;
  const presets = useStylePresets(worldId).data ?? [];
  const [purpose, setPurpose] = useState<MediaPurpose>("portrait");
  const [entityId, setEntityId] = useState("");
  const [style, setStyle] = useState("");
  const [text, setText] = useState("");
  const [negative, setNegative] = useState("");
  const [count, setCount] = useState("1");
  const [size, setSize] = useState("");
  const [duration, setDuration] = useState("");
  const [draftResult, setDraftResult] = useState<PromptDraft | null>(null);
  const [quoted, setQuoted] = useState<{ quote: MediaQuote; signature: string } | null>(null);
  const isImage = ["portrait", "scene", "cover"].includes(purpose);
  const isVoice = purpose === "voice";
  const validCount = Number.isInteger(Number(count)) && Number(count) >= 1 && Number(count) <= 8;
  const validDuration = isImage || isVoice || !duration || (Number.isFinite(Number(duration)) && Number(duration) > 0);
  const body = { purpose, bind_to: entityId ? { entity_id: entityId } : undefined, prompt: { text, negative: isVoice ? undefined : negative || undefined }, style_preset_id: isVoice ? undefined : style || undefined, count: Number(count),
    options: isImage ? (size ? { size } : {}) : (!isVoice && duration ? { duration_s: Number(duration) } : {}),
    ...(!isVoice && draftResult ? { draft: { ...draftResult, text, negative: negative || null, user_edited: draftResult.text !== text || (draftResult.negative ?? "") !== negative } } : {}),
  };
  const signature = JSON.stringify(body);
  const quote = quoted?.signature === signature ? quoted.quote : null;
  const draft = useAction((polish: boolean) => c.POST<PromptDraft>(`/worlds/${worldId}/media/prompt-draft`, { body: { purpose, entity_id: entityId || undefined, text: text || undefined, style_preset_id: style || undefined, polish } }), { onSuccess: (d) => { setText(d.text); setNegative(d.negative ?? ""); setDraftResult(d); }, successText: "描述已生成" });
  const dry = useAction((request: { body: typeof body; signature: string }) => c.POST<MediaQuote>(`/worlds/${worldId}/media/generations`, { body: { ...request.body, dry_run: true } }), { onSuccess: (next, request) => { setQuoted({ quote: next, signature: request.signature }); } });
  const gen = useAction(() => c.POST<GenerationJob>(`/worlds/${worldId}/media/generations`, { body }), { invalidate: [["generations", worldId]], successText: "已开始生成，结果将保存到素材库", onSuccess: () => { setQuoted(null); } });
  if (policy?.media?.generation_enabled === false) return <div className="empty-state world-empty"><h3>当前未开启素材生成</h3><p>可以上传图片或音频。</p></div>;
  const defaultStyleName = presets.find((p) => p.is_default)?.name;
  const cost = quote ? quote.cost_unknown ? "价格未知" : `约 ${money(quote.total_usd_micros)}` : undefined;
  return <section className="world-section">
    <div className="world-generate-layout"><div className="panel world-generation-form"><div className="section-heading"><div><h3>生成素材</h3></div></div>
      <div className="world-form"><div className="form-grid"><Field label="用途"><Select value={purpose} options={PURPOSES} onChange={(next) => { setPurpose(next); setDraftResult(null); }} /></Field><Field label="关联人物或事物"><Select value={entityId} placeholder="不关联" options={entities.map((e) => ({ value: e.id, label: e.name }))} onChange={(next) => { setEntityId(next); setDraftResult(null); }} /></Field></div>
        <Field label={isVoice ? "朗读文本" : "素材描述"} hint={isVoice ? "输入的文字会直接朗读，费用按字数估算。" : undefined}><TextArea value={text} onChange={setText} rows={7} placeholder={isImage ? "描述主体、场景、光线与风格" : isVoice ? "输入需要朗读的台词或旁白" : "描述声音类型、节奏与氛围"} /></Field>
        {!isVoice ? <div className="world-description-actions"><Button loading={draft.isPending && !draft.variables} disabled={draft.isPending} onClick={() => { draft.mutate(false); }}>从世界设定提取描述</Button><small>不花钱</small><Button disabled={!text.trim() || draft.isPending} loading={draft.isPending && draft.variables} onClick={() => { draft.mutate(true); }}>润色描述</Button><small>会花一点钱</small></div> : null}
        <div className="form-grid">{!isVoice ? <Field label="画风"><Select value={style} placeholder={defaultStyleName ? `世界默认 · ${defaultStyleName}` : "使用默认画风"} options={presets.map((p) => ({ value: p.id, label: p.name }))} onChange={setStyle} /></Field> : null}<Field label={isImage ? "生成张数" : "生成段数"} error={!validCount ? "请输入 1 到 8 之间的整数" : undefined}><TextInput type="number" min="1" max="8" step="1" value={count} onChange={setCount} /></Field></div>
        {!isVoice ? <Collapsible className="world-origin" summary="补充细节"><div className="world-form"><Field label="不要出现的内容"><TextInput value={negative} onChange={setNegative} placeholder="写下希望避免的元素" /></Field>{isImage ? <Field label="画面尺寸"><Select value={size} placeholder="使用默认尺寸" options={[{ value: "1024x1024", label: "方形 · 1024 × 1024" }, { value: "1536x1024", label: "横向 · 1536 × 1024" }, { value: "1024x1536", label: "纵向 · 1024 × 1536" }]} onChange={setSize} /></Field> : <Field label="时长（秒）" hint="留空使用默认时长，具体支持范围由生成服务决定。" error={!validDuration ? "时长需要大于 0" : undefined}><TextInput type="number" min="1" value={duration} onChange={setDuration} placeholder="默认" /></Field>}</div></Collapsible> : null}
      </div>
    </div><aside className="world-generation-aside"><h3>生成报价</h3><div className="world-quote"><span>{quote ? "本次预计" : "等待报价"}</span><strong>{cost ?? "—"}</strong><small>{quote ? `共 ${count} ${isImage ? "张图片" : "段声音"}` : "修改描述或生成选项后，需要重新报价"}</small></div><div className="world-generation-buttons"><Button disabled={!text.trim() || !validCount || !validDuration} loading={dry.isPending} onClick={() => { dry.mutate({ body, signature }); }}>{quote ? "重新报价" : "查看预计花费"}</Button><Button className="button-primary" disabled={!quote || !text.trim() || !validCount || !validDuration} loading={gen.isPending} onClick={() => { gen.mutate(); }}>确认并生成</Button></div><p className="world-muted">生成结果自动保存到素材库。</p><Link to={globalSettingsPath("services")}>管理生成服务</Link></aside></div>
    {gen.isError || dry.isError ? <Banner tone="danger">{errorText(gen.error ?? dry.error)}</Banner> : null}
    <div className="section-heading world-generation-history-heading"><div><h3>最近生成记录</h3></div></div><Generations worldId={worldId} />
  </section>;
}
