// glossary-exception: Global settings use model terminology.
import type { MediaAsset, Preferences } from "@fireside/api-client";
import { Avatar, Button, Field, FilePicker, List, MotionReveal, Segmented, Select, Table, TextInput } from "@fireside/ui";
import { useMemo, useState, type CSSProperties, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { useMediaAsset } from "../../entities/media";
import { useMoney } from "../../entities/settings/money";
import { useDoctor, useGlobalUsage, usePreferences } from "../../entities/settings/settings";
import { useClient } from "../../shared/api/client";
import { mediaImageUrl } from "../../shared/api/mediaImage";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { APP_MODULES, GLOBAL_SETTINGS_SECTIONS, sectionItems, type GlobalSettingsKey } from "../../shared/modules";
import { useReadingPrefs, type ReadingFontSize, type StoryFontStyle } from "../../shared/readingPrefs";
import { QueryState } from "../../shared/ui/QueryState";
import { SaveStatus } from "../../shared/ui/SaveStatus";
import { SectionNav } from "../../shared/ui/SectionNav";
import { useAutoSave } from "../../shared/ui/useAutoSave";
import { ModelCatalogPanel } from "../../widgets/ModelCatalogPanel";
import { AgentsSection } from "./GlobalAgentSettings";
import { ModelsSection, OwnerPassphrase, ServicesSection } from "./GlobalServiceSettings";
import { buildDailyUsage, doctorCheckLabel } from "../../entities/settings/providerFormat";
import "./global-settings.css";

type Section = GlobalSettingsKey;

interface BarStyle extends CSSProperties {
  "--bar-pct": string;
}

// Personal preferences
interface PreferencesDraft extends Omit<Preferences, "fx_rate" | "theme"> {
  fxRate: string;
}

const prefsDraft = (prefs: Preferences): PreferencesDraft => {
  const { fx_rate, ...rest } = prefs;

  return {
    display_name: rest.display_name,
    avatar_ref: rest.avatar_ref,
    currency: rest.currency,
    language: rest.language,
    fxRate: String(fx_rate),
  };
};

const validRate = (v: string) => v.trim() !== "" && Number.isFinite(Number(v)) && Number(v) > 0;

function PreferencesForm({ prefs }: { prefs: Preferences }) {
  const c = useClient();
  const source = useMemo(() => prefsDraft(prefs), [prefs]);
  const { prefs: reading, update: updateReading } = useReadingPrefs();

  const auto = useAutoSave(source, ({ fxRate, ...rest }: PreferencesDraft) => c.PUT("/settings/preferences", { body: { ...rest, theme: "dark", fx_rate: Number(fxRate) } }), {
    invalidate: [qk.settings("preferences"), qk.me()],
    valid: (d) => validRate(d.fxRate),
  });

  const p = auto.value;
  const upload = useAction((file: File) => c.upload<MediaAsset>("/media", file, { title: "个人头像" }), { onSuccess: (asset) => { auto.commit({ ...p, avatar_ref: asset.id }); } });
  const avatarImage = useMediaAsset(p.avatar_ref).data?.image;
  const avatarSrc = p.avatar_ref && avatarImage ? mediaImageUrl(avatarImage.key, "thumb") : null;
  const shownName = p.display_name.trim() || "我";

  return (
    <section className="panel" onBlur={auto.flush}>
      <div className="section-heading">
        <h2>{GLOBAL_SETTINGS_SECTIONS.appearance.label}</h2>
        <SaveStatus state={upload.isPending ? "saving" : auto.state} />
      </div>

      <article className="pref-preview-card" aria-label="实时排版预览">
        <div className="pref-preview-card__copy">
          <p className="pref-preview-card__eyebrow">炉边小景 · {shownName}</p>
          <p className="pref-preview-card__story">窗外大雪初停，炭火在铜盆里轻轻噼啪作响，纸页还留着一点松烟味。</p>
          <p className="pref-preview-card__dialogue">「茶还温着，趁热把今夜的线索理一遍吧。」</p>
        </div>
        <div className="pref-preview-card__foot">
          <Button type="button" variant="primary" size="sm">继续这一局</Button>
        </div>
      </article>

      <div className="profile-card-row">
        <div className="profile-card-row__avatar">
          <Avatar name={shownName} src={avatarSrc} size="xl" circle />
          <div className="profile-card-row__avatar-actions">
            <FilePicker
              label="上传个人头像"
              accept="image/png,image/jpeg,image/webp"
              disabled={upload.isPending}
              hint="PNG / JPG / WebP"
              onChange={(file) => { if (file) upload.mutate(file); }}
            />
            {p.avatar_ref ? (
              <Button size="sm" variant="ghost" onClick={() => { auto.commit({ ...p, avatar_ref: null }); }}>移除头像</Button>
            ) : null}
          </div>
        </div>
        <div className="profile-card-row__identity">
          <Field label="显示名称">
            <TextInput value={p.display_name} onChange={(display_name) => { auto.edit({ ...p, display_name }); }} placeholder="显示名称" />
          </Field>
        </div>
      </div>

      <h3>阅读与排版</h3>
      <div className="form-grid pref-reading-grid">
        <Field group label="叙事字体风格" hint="作用于故事流、文档正文与对局笔记。">
          <Segmented<StoryFontStyle>
            aria-label="叙事字体风格"
            value={reading.storyFont}
            onChange={(storyFont) => { updateReading({ storyFont }); }}
            options={[
              { value: "serif", label: "文学衬线" },
              { value: "sans", label: "现代无衬线" },
            ]}
          />
        </Field>
        <Field group label="阅读字号" hint="调整长段落叙事与台词的舒适字号。">
          <Segmented<ReadingFontSize>
            aria-label="阅读字号"
            value={reading.readSize}
            onChange={(readSize) => { updateReading({ readSize }); }}
            options={[
              { value: "sm", label: "紧凑" },
              { value: "md", label: "标准" },
              { value: "lg", label: "宽松" },
            ]}
          />
        </Field>
      </div>

      <h3>货币与语言</h3>
      <div className="form-grid">
        <Field label="显示货币">
          <Select value={p.currency} options={[{ value: "CNY", label: "人民币 · CNY" }, { value: "USD", label: "美元 · USD" }]} onChange={(currency) => { auto.commit({ ...p, currency }); }} />
        </Field>
        <Field label="美元换算汇率" error={validRate(p.fxRate) ? undefined : "请填写大于 0 的换算汇率。"}>
          <TextInput type="number" min="0.0001" step="0.01" value={p.fxRate} onChange={(fxRate) => { auto.edit({ ...p, fxRate }); }} />
        </Field>
        <Field label="界面语言">
          <Select value={p.language} options={[{ value: "zh-CN", label: "简体中文" }]} onChange={(language) => { auto.commit({ ...p, language }); }} />
        </Field>
      </div>
    </section>
  );
}

function AppearanceSection() {
  const q = usePreferences();

  return <QueryState q={q}>{(prefs) => <PreferencesForm prefs={prefs} />}</QueryState>;
}

// Usage labels keyed by the server's open purpose identifiers.
const USAGE_PURPOSE_LABELS = new Map(Object.entries({
  authoring_chat: "创作对话",
  authoring_generate: "生成创作提案",
  gm_turn: "GM 回应",
  gm_plan: "GM 本局计划",
  gm_check: "GM 发出前核对（已停用）",
  seat_turn: "AI 座位发言",
  wiki_rewrite: "改写词条文字",
  summary_draft: "起草词条简介",
  compact: "上下文压缩",
  rule_ai_test: "规则试跑询问",
} satisfies Record<string, string>));

function UsageSection() {
  const [period, setPeriod] = useState("month");
  const q = useGlobalUsage(period);
  const { money, usageCost } = useMoney();

  return (
    <section className="panel">
      <div className="section-heading">
        <div><h2>{GLOBAL_SETTINGS_SECTIONS.usage.label}</h2></div>
        <Select
          aria-label="用量统计时段"
          value={period}
          options={[{ value: "month", label: "本月" }, { value: "week", label: "最近七天" }, { value: "all", label: "全部时间" }]}
          onChange={setPeriod}
        />
      </div>
      <QueryState q={q}>{(usage) => {
        const totalTokens = usage.tokens_in + usage.tokens_out;
        const daily = buildDailyUsage(usage.records ?? [], period);
        const hasActivity = daily.some((day) => day.calls > 0);
        const freeCost = usage.cost_usd_micros === 0;

        return (
          <>
            <dl className="usage-kpi-grid">
              <div className="usage-kpi">
                <dt>累计花费</dt>
                <dd className={freeCost ? "usage-kpi__value is-free" : "usage-kpi__value"}>
                  {freeCost ? "本地模型 · 无费用" : usageCost(usage)}
                </dd>
                {usage.cost_unknown ? <small className="muted">部分服务价格未知</small> : null}
              </div>
              <div className="usage-kpi">
                <dt>服务调用</dt>
                <dd className="usage-kpi__value">
                  {usage.calls.toLocaleString()}
                  <span className="usage-kpi__unit">次</span>
                </dd>
              </div>
              <div className="usage-kpi">
                <dt>文本用量</dt>
                <dd className="usage-kpi__value">
                  {totalTokens.toLocaleString()}
                  <span className="usage-kpi__unit">词元</span>
                </dd>
                <small className="muted">输入 {usage.tokens_in.toLocaleString()} · 输出 {usage.tokens_out.toLocaleString()}</small>
              </div>
            </dl>

            <div className="usage-daily">
              <div className="usage-daily__head">
                <h3>按天趋势</h3>
                <small className="muted">{period === "week" ? "最近 7 天" : "最近 14 天"}</small>
              </div>
              <div className="usage-daily__bars" role="img" aria-label="按天调用次数趋势">
                {daily.map((day) => {
                  const barStyle: BarStyle = { "--bar-pct": String(day.pct) };

                  return (
                    <div
                      key={day.key}
                      className={`usage-daily__col${day.calls > 0 ? " has-data" : ""}`}
                      title={`${day.label}：${String(day.calls)} 次调用 · ${day.tokens.toLocaleString()} 词元`}
                    >
                      <div className="usage-daily__track">
                        <span className="usage-daily__bar" style={barStyle} />
                      </div>
                      <span className="usage-daily__tick">{day.label}</span>
                    </div>
                  );
                })}
              </div>
              {!hasActivity ? <p className="muted usage-daily__empty">这段时间还没有调用记录，开始对话或开局后会在这里看到按天趋势。</p> : null}
            </div>

            <h3>按用途</h3>
            <Table
              rows={usage.by_purpose ?? []}
              rowKey={(row) => row.purpose}
              empty="这段时间还没有发出过调用。"
              columns={[
                { key: "purpose", header: "用途", render: (row) => USAGE_PURPOSE_LABELS.get(row.purpose) ?? "其他调用" },
                { key: "calls", header: "调用次数", render: (row) => row.calls },
                { key: "cost", header: usage.cost_unknown ? "已知费用" : "花费", render: (row) => row.cost_usd_micros === 0 ? "无费用" : money(row.cost_usd_micros) },
              ]}
            />
          </>
        );
      }}</QueryState>
    </section>
  );
}

function SecuritySection() {
  return (
    <section className="panel">
      <div className="section-heading"><div><h2>{GLOBAL_SETTINGS_SECTIONS.security.label}</h2></div></div>
      <OwnerPassphrase />
    </section>
  );
}

function DataSection() {
  const c = useClient();
  const [check, setCheck] = useState(false);
  const doctor = useDoctor(check);
  const [gc, setGc] = useState<{ orphans: number; freed_bytes: number } | null>(null);
  const dry = useAction(() => c.POST<{ scanned: number; orphans: number; freed_bytes: number }>("/media/gc", { body: { dry_run: true } }), { onSuccess: setGc });
  const run = useAction(() => c.POST("/media/gc", { body: { dry_run: false } }), { onSuccess: () => { setGc(null); }, successText: "已清理" });

  return (
    <section className="panel">
      <h2>{GLOBAL_SETTINGS_SECTIONS.data.label}</h2>
      <div className="toolbar">
        <Button loading={doctor.isFetching} onClick={() => { if (check) void doctor.refetch(); else setCheck(true); }}>检查数据状态</Button>
        <Button loading={dry.isPending} onClick={() => { dry.mutate(); }}>查找未使用的素材</Button>
      </div>
      {gc ? <div className="toolbar"><span>可释放 {(gc.freed_bytes / 1e6).toFixed(1)} MB（{gc.orphans} 个文件）</span><Button disabled={gc.orphans === 0} loading={run.isPending} onClick={() => { run.mutate(); }}>确认清理</Button></div> : null}
      {check ? <QueryState q={doctor}>{(d) => <List items={d.checks} itemKey={(x) => x.name} render={(x) => `${doctorCheckLabel(x.name)} · ${x.ok ? "正常" : "异常"}${x.detail ? ` · ${x.detail}` : ""}`} />}</QueryState> : null}
    </section>
  );
}

const SECTION_ITEMS = sectionItems(GLOBAL_SETTINGS_SECTIONS);

/** Type checking requires content for every registered section. */
const SECTION_VIEWS: Record<Section, () => ReactNode> = {
  services: ServicesSection, models: ModelsSection, catalog: ModelCatalogPanel, agents: AgentsSection,
  appearance: AppearanceSection, usage: UsageSection, security: SecuritySection, data: DataSection,
};

export function GlobalSettingsPage() {
  const [params, setParams] = useSearchParams();
  const section = SECTION_ITEMS.find((s) => s.key === params.get("section"))?.key ?? "services";
  const SectionView = SECTION_VIEWS[section];

  return (
    <main className="page global-settings-page">
      <header className="page-header"><div><h1>{APP_MODULES.settings.label}</h1></div></header>
      <div className="settings-layout">
        <SectionNav label="设置分区" items={SECTION_ITEMS} value={section} onChange={(key) => { setParams({ section: key }); }} />
        <div className="settings-content">
          <MotionReveal key={section} variant="fade"><SectionView /></MotionReveal>
        </div>
      </div>
    </main>
  );
}
