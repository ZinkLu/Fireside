// glossary-exception: 本页允许出现"模型"（06-glossary §7 登记的例外）。
import type { Preferences } from "@fireside/api-client";
import { Button, Field, FilePicker, List, Select, Table, TextInput } from "@fireside/ui";
import { useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { useMoney } from "../entities/money";
import { useDoctor, useGlobalUsage, usePreferences } from "../entities/settings";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { QueryState } from "../shared/ui/QueryState";
import { SaveStatus } from "../shared/ui/SaveStatus";
import { SectionNav } from "../shared/ui/SectionNav";
import { useAutoSave } from "../shared/ui/useAutoSave";
import { APP_MODULES, GLOBAL_SETTINGS_SECTIONS, sectionItems, type GlobalSettingsKey } from "../shared/modules";
import { ModelCatalogPanel } from "../widgets/ModelCatalogPanel";
import { AgentsSection } from "./GlobalAgentSettings";
import { ModelsSection, ServicesSection } from "./GlobalServiceSettings";
import "./global-settings.css";

type Section = GlobalSettingsKey;

// ---------------------------------------------------------------- 个人偏好
interface PreferencesDraft extends Omit<Preferences, "fx_rate"> {
  fxRate: string;
}
const prefsDraft = ({ fx_rate, ...rest }: Preferences): PreferencesDraft => ({ ...rest, fxRate: fx_rate === null || fx_rate === undefined ? "" : String(fx_rate) });
const validRate = (v: string) => v.trim() !== "" && Number.isFinite(Number(v)) && Number(v) > 0;

function PreferencesForm({ prefs }: { prefs: Preferences }) {
  const c = useClient();
  const source = useMemo(() => prefsDraft(prefs), [prefs]);
  const auto = useAutoSave(source, ({ fxRate, ...rest }: PreferencesDraft) => c.PUT("/settings/preferences", { body: { ...rest, fx_rate: Number(fxRate) } }), {
    invalidate: [qk.settings("preferences"), qk.me()],
    valid: (d) => validRate(d.fxRate),
  });
  const p = auto.value;
  const upload = useAction((file: File) => c.upload<{ id: string }>("/media", file, { title: "个人头像" }), { onSuccess: (asset) => { auto.commit({ ...p, avatar_ref: asset.id }); } });
  return <section className="panel" onBlur={auto.flush}>
    <div className="section-heading"><h2>{GLOBAL_SETTINGS_SECTIONS.appearance.label}</h2><SaveStatus state={upload.isPending ? "saving" : auto.state} /></div>
    <div className="form-grid">
      <Field label="显示名称"><TextInput value={p.display_name ?? ""} onChange={(display_name) => { auto.edit({ ...p, display_name }); }} placeholder="显示名称" /></Field>
      <Field label="个人头像" hint="上传后立即生效。"><FilePicker label="上传个人头像" accept="image/png,image/jpeg,image/webp" disabled={upload.isPending} hint="PNG / JPG / WebP" onChange={(file) => { if (file) upload.mutate(file); }} />{p.avatar_ref ? <img className="avatar-preview" src={c.url(`/media/${p.avatar_ref}/content`, { variant: "thumb" })} alt="当前的个人头像" width={56} height={56} /> : null}{p.avatar_ref ? <Button onClick={() => { auto.commit({ ...p, avatar_ref: null }); }}>移除头像</Button> : null}</Field>
    </div>
    <Field label="显示主题"><Select value={p.theme ?? "system"} options={[{ value: "system", label: "跟随系统" }, { value: "light", label: "浅色" }, { value: "dark", label: "深色" }]} onChange={(theme) => { auto.commit({ ...p, theme }); }} /></Field>
    <h3>货币与语言</h3>
    <div className="form-grid">
      <Field label="显示货币"><Select value={p.currency} options={[{ value: "CNY", label: "人民币 · CNY" }, { value: "USD", label: "美元 · USD" }]} onChange={(currency) => { auto.commit({ ...p, currency }); }} /></Field>
      <Field label="美元换算汇率" hint="手动设置：1 美元对应多少人民币。" error={validRate(p.fxRate) ? undefined : "请填写大于 0 的换算汇率。"}><TextInput type="number" min="0.0001" step="0.01" value={p.fxRate} onChange={(fxRate) => { auto.edit({ ...p, fxRate }); }} /></Field>
      <Field label="界面语言"><Select value={p.language ?? "zh-CN"} options={[{ value: "zh-CN", label: "简体中文" }]} onChange={(language) => { auto.commit({ ...p, language }); }} /></Field>
    </div>
  </section>;
}

function AppearanceSection() {
  const q = usePreferences();
  return <QueryState q={q}>{(prefs) => <PreferencesForm prefs={prefs} />}</QueryState>;
}

const USAGE_PURPOSE_LABELS: Record<string, string> = {
  authoring_chat: "创作对话",
  authoring_generate: "生成创作提案",
  actor_turn: "演员演出",
  director_instruct: "幕前指令",
  narrator: "旁白",
  summary: "幕总结",
  distill: "整理记忆",
  monologue: "改写角色记忆",
  inner_monologue: "内心独白",
  classify_action: "识别角色行动",
  classify_ooc: "整理桌外反馈",
  conflict_semantic: "检查设定冲突",
  direction_suggest: "建议剧情方向",
  driver_autopilot: "自动推进",
  render_prose: "导出文字润色",
  embed: "语义检索",
  rulebook_extract: "提取规则与设定",
  script_import: "导入剧本",
  script_split: "剧本分段",
  script_extract: "提取剧本内容",
  fold_rewrite: "合并流程图时改写设定",
  media_prompt: "生成素材描述",
  image_generate: "图像生成",
  audio_generate: "音频生成",
};

function UsageSection() {
  const [period, setPeriod] = useState("month");
  const q = useGlobalUsage(period);
  const { money, usageCost } = useMoney();
  const modalityLabels: Record<string, string> = { text: "文本", image: "图像", audio: "音频", embedding: "嵌入（语义检索）" };
  return <section className="panel"><div className="section-heading"><div><h2>{GLOBAL_SETTINGS_SECTIONS.usage.label}</h2></div><Select aria-label="用量统计时段" value={period} options={[{ value: "month", label: "本月" }, { value: "week", label: "最近七天" }, { value: "all", label: "全部时间" }]} onChange={setPeriod} /></div><QueryState q={q}>{(usage) => <><dl className="summary-list"><div><dt>累计花费</dt><dd>{usageCost(usage)}{usage.cost_unknown ? <small> · 部分服务价格未知</small> : null}</dd></div><div><dt>服务调用</dt><dd>{usage.calls.toLocaleString()} 次</dd></div><div><dt>文本用量</dt><dd>{(usage.tokens_in + usage.tokens_out).toLocaleString()} 字符</dd></div></dl><h3>按用途</h3><Table rows={usage.by_purpose ?? []} rowKey={(row) => row.purpose} empty="暂无调用记录。" columns={[{ key: "purpose", header: "用途", render: (row) => USAGE_PURPOSE_LABELS[row.purpose] ?? row.purpose }, { key: "calls", header: "调用次数", render: (row) => row.calls }, { key: "cost", header: usage.cost_unknown ? "已知费用" : "花费", render: (row) => money(row.cost_usd_micros) }]} /><h3>按内容类型{usage.cost_unknown ? " · 已知费用" : ""}</h3><Table rows={usage.by_modality ?? []} rowKey={(row) => row.modality} empty="暂无调用记录。" columns={[{ key: "modality", header: "内容类型", render: (row) => modalityLabels[row.modality] ?? row.modality }, { key: "cost", header: usage.cost_unknown ? "已知费用" : "花费", render: (row) => money(row.cost_usd_micros) }]} /></>}</QueryState></section>;
}

function DataSection() {
  const c = useClient();
  const [check, setCheck] = useState(false);
  const doctor = useDoctor(check);
  const [gc, setGc] = useState<{ orphans: number; freed_bytes: number } | null>(null);
  const dry = useAction(() => c.POST<{ scanned: number; orphans: number; freed_bytes: number }>("/media/gc", { body: { dry_run: true } }), { onSuccess: setGc });
  const run = useAction(() => c.POST("/media/gc", { body: { dry_run: false } }), { onSuccess: () => { setGc(null); }, successText: "已清理" });
  return <section className="panel">
    <h2>{GLOBAL_SETTINGS_SECTIONS.data.label}</h2><p className="muted">内容保存在当前 Fireside 服务所在的机器上。备份时请同时保留数据库和素材文件夹。</p>
    <div className="toolbar"><Button loading={doctor.isFetching} onClick={() => { if (check) void doctor.refetch(); else setCheck(true); }}>检查数据状态</Button><Button loading={dry.isPending} onClick={() => { dry.mutate(); }}>查找未使用的素材</Button></div>
    {gc ? <div className="toolbar"><span>可释放 {(gc.freed_bytes / 1e6).toFixed(1)} MB（{gc.orphans} 个文件）</span><Button disabled={gc.orphans === 0} loading={run.isPending} onClick={() => { run.mutate(); }}>确认清理</Button></div> : null}
    {check ? <QueryState q={doctor}>{(d) => <List items={d.checks} itemKey={(x) => x.name} render={(x) => `${x.name} · ${x.ok ? "正常" : "异常"}${x.detail ? ` · ${x.detail}` : ""}`} />}</QueryState> : null}
  </section>;
}

/** 旧链接里的分区名：拆分前的「服务配置」，以及文本与图像、音频分开时的两个分区。 */
const LEGACY_SECTIONS: Partial<Record<string, Section>> = { keys: "services", media: "models" };
const SECTION_ITEMS = sectionItems(GLOBAL_SETTINGS_SECTIONS);
/** 每个登记的分区都必须有内容：少一个分区类型检查就不过。 */
const SECTION_VIEWS: Record<Section, () => ReactNode> = {
  services: ServicesSection, models: ModelsSection, catalog: ModelCatalogPanel, agents: AgentsSection,
  appearance: AppearanceSection, usage: UsageSection, data: DataSection,
};

export function GlobalSettingsPage() {
  const [params, setParams] = useSearchParams();
  const rawSection = params.get("section") ?? "";
  const section = SECTION_ITEMS.find((s) => s.key === rawSection)?.key ?? LEGACY_SECTIONS[rawSection] ?? "services";
  const SectionView = SECTION_VIEWS[section];
  return <main className="page global-settings-page"><header className="page-header"><div><h1>{APP_MODULES.settings.label}</h1></div><Link to="/">返回{APP_MODULES.home.label}</Link></header><div className="settings-layout"><SectionNav label="设置分区" items={SECTION_ITEMS} value={section} onChange={(key) => { setParams({ section: key }); }} /><div className="settings-content"><SectionView /></div></div></main>;
}
