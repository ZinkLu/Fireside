// 世界的声线（19-media.md §2.7）：旁白一条、每个人物一条。选用哪个来配、调声音参数、写一句试听台词，
// 生成几段试听比较，采用满意的那段；改了声线后，舞台上已配的句子会标出"声线改过"，可以按需重配。
import type { Entity, GenerationJob, MediaQuote, VoiceProfile } from "@fireside/api-client";
import { defaultSampleText, isHiddenVoiceOption, voiceOptionLabel, voiceSettingsSummary } from "@fireside/domain";
import { AudioPlayer, Banner, Button, Dialog, Field, Select, TextArea, TextInput } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useEntities } from "../entities/world";
import { useMediaRouting } from "../entities/settings";
import { useMoney } from "../entities/money";
import { useSpeechModels, useVoiceProfiles, voiceKeys, type SpeechModel, type SpeechOptionSpec } from "../entities/voice";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { useMediaUrl } from "../shared/api/useMediaUrl";
import { errorText } from "../shared/i18n/errors";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { QueryState } from "../shared/ui/QueryState";
import { EntityWikiAvatar } from "./wiki/EntityWiki";
import "./voice/voice.css";

type Options = Record<string, unknown>;

/** 模型目录里的参数值只会是字符串 / 数字 / 布尔；其余（缺省 null）显示为空。 */
function optionText(value: unknown): string {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean" ? String(value) : "";
}

function SamplePlayer({ assetId, label }: { assetId: string; label: string }) {
  const media = useMediaUrl(`/media/${assetId}/content`);
  if (media.error) return <small role="alert">试听暂时无法载入：{media.error}</small>;
  return media.url ? <AudioPlayer preload="none" src={media.url} label={label} /> : <small role="status">正在载入试听…</small>;
}

function OptionField({ name, spec, value, onChange }: { name: string; spec: SpeechOptionSpec; value: unknown; onChange: (next: unknown) => void }) {
  const label = voiceOptionLabel(name);
  if (spec.kind === "enum") {
    const values = (spec.values ?? []).map(String);
    const fallback = optionText(spec.default);
    return <Field label={label}><Select value={optionText(value)} placeholder={fallback ? `缺省 · ${fallback}` : "缺省"} options={values.map((v) => ({ value: v, label: v }))} onChange={(next) => { onChange(next || undefined); }} /></Field>;
  }
  if (spec.kind === "int" || spec.kind === "float") {
    const fallback = optionText(spec.default);
    const range = typeof spec.min === "number" && typeof spec.max === "number" ? `范围 ${String(spec.min)}–${String(spec.max)}，` : "";
    return <Field label={label} hint={`${range}留空用缺省${fallback ? ` ${fallback}` : ""}`}>
      <TextInput type="number" value={optionText(value)} min={spec.min ?? undefined} max={spec.max ?? undefined} step={spec.kind === "int" ? 1 : 0.05} placeholder="缺省" onChange={(next) => { onChange(next === "" ? undefined : Number(next)); }} />
    </Field>;
  }
  if (name === "instructions") return <Field label={label} hint="用一两句话描述音色与语气，例如：低沉沙哑，语速偏慢，带一点疲惫。"><TextArea rows={2} value={typeof value === "string" ? value : ""} onChange={(next) => { onChange(next || undefined); }} /></Field>;
  return <Field label={label}><TextInput value={typeof value === "string" ? value : ""} onChange={(next) => { onChange(next || undefined); }} /></Field>;
}

interface Audition { jobId: string; model: string; options: Options; text: string }

function AuditionRow({ audition, adopting, onAdopt }: { audition: Audition; adopting: boolean; onAdopt: (assetId: string) => void }) {
  const c = useClient();
  const job = useQuery({
    queryKey: ["generation", audition.jobId],
    queryFn: () => c.GET<GenerationJob>(`/media/generations/${audition.jobId}`),
    refetchInterval: (q) => q.state.data?.status === "queued" || q.state.data?.status === "running" ? 1000 : false,
  });
  const j = job.data;
  const assetId = j?.status === "succeeded" ? j.output_asset_ids.at(0) : undefined;
  const summary = voiceSettingsSummary(audition.options) || "缺省声音";
  return <li className="voice-audition">
    <div className="voice-audition-meta"><strong>{summary}</strong><small>{audition.model || "按设置选择"}</small></div>
    {assetId ? <SamplePlayer assetId={assetId} label={`试听：${summary}`} /> : j?.status === "failed" || j?.status === "cancelled" ? <small role="alert">{j.error?.reason === "content_policy" ? "生成服务没有接受这句台词，换个说法再试。" : j.error?.message ?? "这段试听没有生成出来。"}</small> : <small role="status">正在生成试听…</small>}
    {assetId ? <Button loading={adopting} onClick={() => { onAdopt(assetId); }}>采用这个声音</Button> : null}
  </li>;
}

function VoiceProfileDialog({ worldId, entity, profile, onClose }: { worldId: string; entity: Entity | null; profile: VoiceProfile | undefined; onClose: () => void }) {
  const c = useClient();
  const { money } = useMoney();
  const models = useSpeechModels();
  const routing = useMediaRouting().data;
  const available = (models.data ?? []).filter((m) => m.availability?.ok !== false);
  // 作者选过就用选的；否则：已有声线的模型 > 全局为配音选的模型 > 第一个可用的（目录载入后才知道）> 按设置路由
  const [picked, setModel] = useState<string | null>(profile ? profile.model ?? "" : null);
  const model = picked ?? [routing?.purpose_model.voice, available.at(0)?.id].find(Boolean) ?? "";
  const [options, setOptions] = useState<Options>(profile?.options ?? {});
  const savedText = profile?.sample_text.trim() ?? "";
  const [text, setText] = useState(savedText !== "" ? savedText : defaultSampleText(entity?.name ?? null, entity?.summary));
  const [auditions, setAuditions] = useState<Audition[]>([]);
  const spec: SpeechModel | undefined = models.data?.find((m) => m.id === model);
  const fields = Object.entries(spec?.options ?? {}).filter(([key]) => !isHiddenVoiceOption(key));
  const cleanOptions = Object.fromEntries(Object.entries(options).filter(([key, value]) => value !== undefined && value !== "" && (!spec || key in spec.options)));
  const target = entity ? `「${entity.name}」` : "旁白";
  const body = { purpose: "voice" as const, model: model || undefined, options: cleanOptions, prompt: { text }, bind_to: entity ? { entity_id: entity.id } : undefined, title_hint: `试听 · ${entity?.name ?? "旁白"}` };
  const quote = useQuery({
    queryKey: ["voiceAuditionQuote", worldId, JSON.stringify(body)],
    queryFn: () => c.POST<MediaQuote>(`/worlds/${worldId}/media/generations`, { body: { ...body, dry_run: true } }),
    enabled: Boolean(text.trim()),
  });
  const cost = quote.data ? quote.data.cost_unknown ? "价格未知" : `约 ${money(quote.data.total_usd_micros)}` : undefined;
  const audition = useAction(() => c.POST<GenerationJob>(`/worlds/${worldId}/media/generations`, { body }), {
    invalidate: [["generations", worldId]],
    onSuccess: (job) => { setAuditions((prev) => [{ jobId: job.id, model, options: cleanOptions, text }, ...prev]); },
  });
  const save = useAction((vars: { model: string; options: Options; text: string; sample: string | null }) => c.PUT<VoiceProfile>(`/worlds/${worldId}/voice-profiles`, { body: { entity_id: entity?.id ?? null, model: vars.model || null, options: vars.options, sample_text: vars.text, sample_asset_id: vars.sample } }), {
    invalidate: [voiceKeys.profiles(worldId), ["voiceLines"]], successText: `${target}的声线已保存`, onSuccess: onClose,
  });
  const remove = useAction(() => c.DELETE(`/voice-profiles/${profile?.id ?? ""}`), { invalidate: [voiceKeys.profiles(worldId), ["voiceLines"]], successText: `已清除${target}的声线`, onSuccess: onClose });
  const unchanged = profile !== undefined && (profile.model ?? "") === model && JSON.stringify(profile.options) === JSON.stringify(cleanOptions) && profile.sample_text === text.trim();
  return <Dialog open onClose={onClose} title={`${target}的声线`} footer={<div className="toolbar">
    {profile ? <ConfirmButton danger loading={remove.isPending} confirmation="清除后使用缺省声音；已经配好的句子不受影响。" onConfirm={() => { remove.mutate(); }}>清除声线</ConfirmButton> : null}
    <Button loading={save.isPending} onClick={() => { save.mutate({ model, options: cleanOptions, text: text.trim(), sample: unchanged ? profile.sample_asset_id : null }); }}>只保存设置</Button>
  </div>}>
    <div className="world-form">
      <QueryState q={models} loading="正在读取可用的配音服务…">{(items) => items.length ? <Field label="用哪个来配" hint={model ? undefined : "按全局设置里为人物语音选择的服务。选定一个后才能调整声音。"}>
        <Select value={model} placeholder="按设置选择" options={items.map((m) => ({ value: m.id, label: `${m.id}${m.availability?.ok === false ? "（暂不可用）" : ""}` }))} onChange={(next) => { setModel(next); setOptions({}); }} />
      </Field> : <Banner tone="info">还没有能配音的服务。请在设置里接入一个，或使用离线测试服务。</Banner>}</QueryState>
      {fields.length ? <div className="form-grid">{fields.map(([key, s]) => <OptionField key={key} name={key} spec={s} value={options[key]} onChange={(next) => { setOptions({ ...options, [key]: next }); }} />)}</div> : null}
      <Field label="试听台词" hint="用一句有代表性的话来比较不同的声音。"><TextArea rows={3} value={text} onChange={setText} /></Field>
      <div className="toolbar"><Button className="button-primary" disabled={!text.trim()} cost={cost} loading={audition.isPending} onClick={() => { audition.mutate(); }}>生成试听</Button><small className="world-muted">按字数计费；试听也会保存到素材库。</small></div>
      {quote.isError ? <Banner tone="danger">{errorText(quote.error)}</Banner> : null}
      {profile?.sample_asset_id && !auditions.length ? <div className="voice-current-sample"><span>现在的试听</span><SamplePlayer assetId={profile.sample_asset_id} label={`${target}现在的声音`} /></div> : null}
      {auditions.length ? <ul className="voice-auditions" aria-label="试听记录">{auditions.map((a) => <AuditionRow key={a.jobId} audition={a} adopting={save.isPending} onAdopt={(assetId) => { save.mutate({ model: a.model, options: a.options, text: a.text.trim(), sample: assetId }); }} />)}</ul> : null}
    </div>
  </Dialog>;
}

function VoiceRow({ worldId, entity, profile }: { worldId: string; entity: Entity | null; profile: VoiceProfile | undefined }) {
  const [editing, setEditing] = useState(false);
  const name = entity?.name ?? "旁白";
  const summary = profile ? [profile.model, voiceSettingsSummary(profile.options)].filter(Boolean).join(" · ") || "缺省声音" : "还没有设置，配音时使用缺省声音";
  return <li className="voice-row">
    {entity ? <EntityWikiAvatar entity={entity} /> : <span className="entity-wiki-avatar voice-narrator-mark" aria-hidden="true"><span>旁</span></span>}
    <div className="voice-row-copy"><strong>{name}</strong><small>{entity ? "念这个人的台词" : "念旁白与动作"} · {summary}</small></div>
    <div className="voice-row-sample">{profile?.sample_asset_id ? <SamplePlayer assetId={profile.sample_asset_id} label={`${name}的声音`} /> : null}</div>
    <Button onClick={() => { setEditing(true); }}>{profile ? "调整声线" : "设置声线"}</Button>
    {editing ? <VoiceProfileDialog worldId={worldId} entity={entity} profile={profile} onClose={() => { setEditing(false); }} /> : null}
  </li>;
}

/** 世界页"声线"分页：旁白 + 全部在用的人物。 */
export function VoicesPanel({ worldId }: { worldId: string }) {
  const profiles = useVoiceProfiles(worldId);
  const entities = useEntities(worldId, "character");
  const byTarget = new Map((profiles.data ?? []).map((p) => [p.entity_id ?? "narrator", p]));
  return <section className="world-section voices-panel" aria-labelledby="voices-heading">
    <div className="section-heading"><div><h2 id="voices-heading">声线</h2><p className="world-muted">旁白声线念旁白与动作，人物声线念这个人的台词。设好后，在舞台的稿纸上可以逐句或整幕配音，也可以在剧本设置里打开自动配音。</p></div></div>
    <QueryState q={profiles} loading="正在读取声线…">{() => <QueryState q={entities} loading="正在读取人物…">{(items) => <ul className="voice-rows">
      <VoiceRow worldId={worldId} entity={null} profile={byTarget.get("narrator")} />
      {items.filter((e) => e.status !== "archived").map((e) => <VoiceRow key={e.id} worldId={worldId} entity={e} profile={byTarget.get(e.id)} />)}
    </ul>}</QueryState>}</QueryState>
  </section>;
}
