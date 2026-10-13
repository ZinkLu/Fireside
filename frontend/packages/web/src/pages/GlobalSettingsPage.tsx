// glossary-exception: 本页允许出现"模型"（06-glossary §7 登记的例外）。
import type { Preferences } from "@fireside/api-client";
import { Button, Field, FilePicker, List, Select, Table, TextInput } from "@fireside/ui";
import { useMemo, useState } from "react";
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
import { ModelCatalogPanel } from "../widgets/ModelCatalogPanel";
import { AgentsSection } from "./GlobalAgentSettings";
import { ModelsSection, ServicesSection } from "./GlobalServiceSettings";
import "./global-settings.css";

type Section = "services" | "models" | "catalog" | "agents" | "appearance" | "usage" | "data";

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
    <div className="section-heading"><h2>个人偏好</h2><SaveStatus state={upload.isPending ? "saving" : auto.state} /></div>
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
  actor_turn: "角色演出",
  director_instruct: "导演指令",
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
  fold_rewrite: "折叠设定改写",
  media_prompt: "生成素材描述",
  image_generate: "图片生成",
  audio_generate: "声音生成",
};

function UsageSection() {
  const [period, setPeriod] = useState("month");
  const q = useGlobalUsage(period);
  const { money, usageCost } = useMoney();
  const modalityLabels: Record<string, string> = { text: "文字与推演", image: "图片生成", audio: "声音生成", embedding: "语义检索" };
  return <section className="panel"><div className="section-heading"><div><h2>用量与花费</h2></div><Select aria-label="用量统计时段" value={period} options={[{ value: "month", label: "本月" }, { value: "week", label: "最近七天" }, { value: "all", label: "全部时间" }]} onChange={setPeriod} /></div><QueryState q={q}>{(usage) => <><dl className="summary-list"><div><dt>累计花费</dt><dd>{usageCost(usage)}{usage.cost_unknown ? <small> · 部分服务价格未知</small> : null}</dd></div><div><dt>服务调用</dt><dd>{usage.calls.toLocaleString()} 次</dd></div><div><dt>文字用量</dt><dd>{(usage.tokens_in + usage.tokens_out).toLocaleString()} 字符</dd></div></dl><h3>按用途</h3><Table rows={usage.by_purpose ?? []} rowKey={(row) => row.purpose} empty="暂无调用记录。" columns={[{ key: "purpose", header: "用途", render: (row) => USAGE_PURPOSE_LABELS[row.purpose] ?? row.purpose }, { key: "calls", header: "调用次数", render: (row) => row.calls }, { key: "cost", header: usage.cost_unknown ? "已知费用" : "花费", render: (row) => money(row.cost_usd_micros) }]} /><h3>按内容类型{usage.cost_unknown ? " · 已知费用" : ""}</h3><Table rows={usage.by_modality ?? []} rowKey={(row) => row.modality} empty="暂无调用记录。" columns={[{ key: "modality", header: "内容类型", render: (row) => modalityLabels[row.modality] ?? row.modality }, { key: "cost", header: usage.cost_unknown ? "已知费用" : "花费", render: (row) => money(row.cost_usd_micros) }]} /></>}</QueryState></section>;
}

function DataSection() {
  const c = useClient();
  const [check, setCheck] = useState(false);
  const doctor = useDoctor(check);
  const [gc, setGc] = useState<{ orphans: number; freed_bytes: number } | null>(null);
  const dry = useAction(() => c.POST<{ scanned: number; orphans: number; freed_bytes: number }>("/media/gc", { body: { dry_run: true } }), { onSuccess: setGc });
  const run = useAction(() => c.POST("/media/gc", { body: { dry_run: false } }), { onSuccess: () => { setGc(null); }, successText: "已清理" });
  return <section className="panel">
    <h2>数据与维护</h2><p className="muted">内容保存在当前 Fireside 服务所在的机器上。备份时请同时保留数据库和素材文件夹。</p>
    <div className="toolbar"><Button loading={doctor.isFetching} onClick={() => { if (check) void doctor.refetch(); else setCheck(true); }}>检查数据状态</Button><Button loading={dry.isPending} onClick={() => { dry.mutate(); }}>查找未使用的素材</Button></div>
    {gc ? <div className="toolbar"><span>可释放 {(gc.freed_bytes / 1e6).toFixed(1)} MB（{gc.orphans} 个文件）</span><Button disabled={gc.orphans === 0} loading={run.isPending} onClick={() => { run.mutate(); }}>确认清理</Button></div> : null}
    {check ? <QueryState q={doctor}>{(d) => <List items={d.checks} itemKey={(x) => x.name} render={(x) => `${x.name} · ${x.ok ? "正常" : "异常"}${x.detail ? ` · ${x.detail}` : ""}`} />}</QueryState> : null}
  </section>;
}

const SETTINGS_SECTIONS: { key: Section; label: string; description: string; group: string }[] = [
  { key: "services", label: "服务与钥匙", description: "文字与画与音的服务", group: "推演" },
  { key: "models", label: "模型分配", description: "缺省模型与各用途", group: "推演" },
  { key: "catalog", label: "模型目录", description: "价格、上下文与能力", group: "推演" },
  { key: "agents", label: "Agent", description: "运行引擎与 Agent 模板", group: "推演" },
  { key: "appearance", label: "个人偏好", description: "名称、头像与显示", group: "我与数据" },
  { key: "usage", label: "用量与花费", description: "调用次数与费用", group: "我与数据" },
  { key: "data", label: "数据与维护", description: "检查与清理", group: "我与数据" },
];
/** 旧链接里的分区名：拆分前的「服务配置」，以及按文字 / 画与音分开时的两个分区。 */
const LEGACY_SECTIONS: Partial<Record<string, Section>> = { keys: "services", media: "models" };

export function GlobalSettingsPage() {
  const [params, setParams] = useSearchParams();
  const rawSection = params.get("section") ?? "";
  const section = SETTINGS_SECTIONS.find((s) => s.key === rawSection)?.key ?? LEGACY_SECTIONS[rawSection] ?? "services";
  return <main className="page global-settings-page"><header className="page-header"><div><h1>全局设置</h1></div><Link to="/">返回书房</Link></header><div className="settings-layout"><SectionNav label="全局设置分类" items={SETTINGS_SECTIONS} value={section} onChange={(key) => { setParams({ section: key }); }} /><div className="settings-content">{section === "services" ? <ServicesSection /> : section === "models" ? <ModelsSection /> : section === "catalog" ? <ModelCatalogPanel /> : section === "agents" ? <AgentsSection /> : section === "appearance" ? <AppearanceSection /> : section === "usage" ? <UsageSection /> : <DataSection />}</div></div></main>;
}
