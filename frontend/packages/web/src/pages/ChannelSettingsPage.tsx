import type { ChannelSettings, ChannelSummary, PermissionMatrix } from "@fireside/api-client";
import { terms } from "@fireside/domain";
import { Button, Field, Select, TextInput, Toggle } from "@fireside/ui";
import { useMemo } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useChannel, useChannelSettings, usePermissions } from "../entities/channel";
import { usePolicy } from "../entities/settings";
import { StoryThemePanel } from "../features/themes/StoryThemePanel";
import { useClient } from "../shared/api/client";
import { qk } from "../shared/api/qk";
import { useAction } from "../shared/api/useAction";
import { ConfirmButton } from "../shared/ui/ConfirmButton";
import { QueryState } from "../shared/ui/QueryState";
import { SaveStatus } from "../shared/ui/SaveStatus";
import { SectionNav } from "../shared/ui/SectionNav";
import { mergeSaveStates, useAutoSave, type AutoSave } from "../shared/ui/useAutoSave";
import { useChannelScope } from "../shared/view/channelScope";
import { CastSection } from "./ChannelCastSection";
import { APP_MODULES, GLOBAL_SETTINGS_SECTIONS, STORY_MODULES, STORY_SETTINGS_SECTIONS, globalSettingsPath, sectionItems, storyPath, type StorySettingsKey } from "../shared/modules";
import "./channel-settings.css";

const SETTINGS_SECTIONS = sectionItems(STORY_SETTINGS_SECTIONS);
type SettingsSection = StorySettingsKey;
/** 旧链接里的分区名：席位并入「席位与 Agent」，导出与归档拆开（导出在剧本顶栏的「导出与发布」）。 */
const LEGACY_SECTIONS: Partial<Record<string, SettingsSection>> = { seats: "cast", export: "basic" };

const MECHANISMS: [keyof PermissionMatrix, string, string][] = [
  ["narrator", terms.narrator, "描述环境、推进场景，所有席位都能看见。"],
  ["director_channel", terms.subChannel.director, "开幕前向指定角色下达指令，其他角色不可见。"],
  ["private_channel", "私下交谈", "允许角色私下说话，旁人只看得到现场的迹象。"],
  ["ooc_channel", terms.subChannel.ooc, "允许角色跳出戏讨论，帮助发现模组中的问题。"],
  ["adjudication", terms.subChannel.adjudication, "通过骰子与难度作出裁定，对外公开结果。"],
];
const PRESETS: Record<"screenwriter" | "trpg", PermissionMatrix> = {
  screenwriter: { preset: "screenwriter", director_channel: true, narrator: true, adjudication: false, ooc_channel: false, private_channel: true, direction_kind: "destination", agent_persona_kind: "character", driver_label: "导演" },
  trpg: { preset: "trpg", director_channel: false, narrator: true, adjudication: true, ooc_channel: true, private_channel: true, direction_kind: "obstacle", agent_persona_kind: "player", driver_label: "GM" },
};

// ---------------------------------------------------------------- 剧本级推演设置（模式与推演两个分区共用一份草稿）
interface SettingsDraft {
  parallelLimit: string;
  roundsDefault: string;
  quoteBeforeRun: boolean | null;
  semanticConflicts: boolean;
  voiceAuto: boolean;
  cueLevel: "none" | "observable_cue";
  cueOnFailure: string;
  reveal: string;
  rulesEngine: string;
  suspensionThreshold: string;
  deadFactThreshold: string;
}

const settingsDraft = (s: ChannelSettings): SettingsDraft => ({
  parallelLimit: s.parallel_limit === null ? "" : String(s.parallel_limit),
  roundsDefault: String(s.rounds_default),
  quoteBeforeRun: s.quote_before_run,
  semanticConflicts: s.semantic_conflicts,
  voiceAuto: s.voice?.auto ?? false,
  cueLevel: s.cue_level_default ?? "none",
  cueOnFailure: s.cue_on_failure ?? "first",
  reveal: s.adjudication?.reveal ?? "margin_band",
  rulesEngine: s.adjudication?.rules_engine ?? "generic-d20",
  suspensionThreshold: String(s.insight?.suspension_threshold ?? 5),
  deadFactThreshold: String(s.insight?.dead_fact_threshold ?? 5),
});

const settingsBody = (base: ChannelSettings, d: SettingsDraft): ChannelSettings => ({
  ...base,
  parallel_limit: d.parallelLimit.trim() ? Number(d.parallelLimit) : null,
  rounds_default: Number(d.roundsDefault),
  quote_before_run: d.quoteBeforeRun,
  semantic_conflicts: d.semanticConflicts,
  voice: { auto: d.voiceAuto },
  cue_level_default: d.cueLevel,
  cue_on_failure: d.cueOnFailure,
  adjudication: { reveal: d.reveal, rules_engine: d.rulesEngine.trim() },
  insight: { suspension_threshold: Number(d.suspensionThreshold), dead_fact_threshold: Number(d.deadFactThreshold) },
});

const positiveInt = (v: string, max = Infinity) => /^\d+$/.test(v.trim()) && Number(v) >= 1 && Number(v) <= max;
const settingsErrors = (d: SettingsDraft) => ({
  parallelLimit: !d.parallelLimit.trim() || positiveInt(d.parallelLimit) ? undefined : "请填写正整数，或留空跟随全局。",
  roundsDefault: positiveInt(d.roundsDefault, 20) ? undefined : "请填写 1–20 的整数。",
  rulesEngine: d.rulesEngine.trim() ? undefined : "请填写裁定规则。",
  suspensionThreshold: positiveInt(d.suspensionThreshold) ? undefined : "请填写正整数。",
  deadFactThreshold: positiveInt(d.deadFactThreshold) ? undefined : "请填写正整数。",
});
const settingsValid = (d: SettingsDraft) => Object.values(settingsErrors(d)).every((e) => !e);

function useSettingsAutoSave(channelId: string, settings: ChannelSettings) {
  const c = useClient();
  const source = useMemo(() => settingsDraft(settings), [settings]);
  return useAutoSave(source, (d: SettingsDraft) => c.PUT(`/channels/${channelId}/settings`, { body: settingsBody(settings, d) }), {
    invalidate: [qk.channelSettings(channelId), qk.channel(channelId)],
    valid: settingsValid,
  });
}

// ---------------------------------------------------------------- 基本
function BasicSection({ channel }: { channel: ChannelSummary }) {
  const c = useClient();
  const nav = useNavigate();
  const auto = useAutoSave(channel.title, (title: string) => c.PATCH(`/channels/${channel.id}`, { body: { title: title.trim() } }), {
    invalidate: [qk.channel(channel.id), ["channels"]],
    valid: (title) => Boolean(title.trim()),
  });
  const archive = useAction(() => c.DELETE(`/channels/${channel.id}`), { invalidate: [["channels"]], onSuccess: () => { void nav("/"); } });
  return <>
    <section className="panel" onBlur={auto.flush}>
      <div className="section-heading"><h2>{STORY_SETTINGS_SECTIONS.basic.label}</h2><SaveStatus state={auto.state} /></div>
      <Field label="剧本名称" error={auto.value.trim() ? undefined : "剧本名称不能为空。"}><TextInput value={auto.value} onChange={auto.edit} /></Field>
      <p className="muted">导出或发布这部剧本在<Link to={storyPath(channel.id, "export")}>{STORY_MODULES.export.label}</Link>；世界模组从<Link to={`/worlds/${channel.world_id}`}>世界页</Link>导出。</p>
    </section>
    <section className="panel danger-zone">
      <div className="section-heading"><div><h2>归档剧本</h2><small className="muted">归档后不再出现在首页与剧本列表中，内容不会删除。</small></div></div>
      <ConfirmButton danger loading={archive.isPending} confirmation="归档这部剧本？之后它不再出现在首页与剧本列表中。" onConfirm={() => { archive.mutate(); }}>归档剧本</ConfirmButton>
    </section>
  </>;
}

// ---------------------------------------------------------------- 模式（各功能的细项就地展开）
function ModeForm({ channelId, matrix, settings }: { channelId: string; matrix: PermissionMatrix; settings: AutoSave<SettingsDraft> }) {
  const c = useClient();
  const trpgEnabled = usePolicy().data?.trpg_enabled !== false;
  const auto = useAutoSave(matrix, (body: PermissionMatrix) => c.PUT(`/channels/${channelId}/permissions`, { body }), {
    invalidate: [qk.permissions(channelId), qk.channel(channelId)],
    valid: (m) => Boolean(m.driver_label.trim()),
  });
  const m = auto.value;
  const s = settings.value;
  const err = settingsErrors(s);
  const choose = (next: PermissionMatrix) => { auto.commit(next.direction_kind === "obstacle" ? { ...next, director_channel: false } : next); };
  const custom = (patch: Partial<PermissionMatrix>) => { choose({ ...m, ...patch, preset: "custom" }); };
  const presetHint = m.preset === "screenwriter" ? "指定剧情目标，由角色推演。" : m.preset === "trpg" ? "设置障碍，由角色应对并通过规则裁定。" : "下面的功能已单独调整。";
  return <section className="panel" onBlur={() => { auto.flush(); settings.flush(); }}>
    <div className="section-heading"><h2>{STORY_SETTINGS_SECTIONS.mode.label}</h2><SaveStatus state={mergeSaveStates(auto.state, settings.state)} /></div>
    <Field label="模式预设" hint={presetHint}><Select value={m.preset} options={[{ value: "screenwriter", label: "编剧" }, { value: "trpg", label: trpgEnabled ? "跑团" : "跑团（未启用）", disabled: !trpgEnabled }, ...(m.preset === "custom" ? [{ value: "custom", label: "自定义" }] : [])]} onChange={(value) => { if (value === "screenwriter" || value === "trpg") choose(PRESETS[value]); }} /></Field>
    <h3>启用的功能</h3>
    <div className="stack mechanism-list">{MECHANISMS.map(([key, label, description]) => <div key={key} className="mechanism">
      <Toggle checked={Boolean(m[key])} label={label} description={description} locked={key === "director_channel" && m.direction_kind === "obstacle"} onChange={(value) => { custom({ [key]: value }); }} />
      {key === "private_channel" && m.private_channel ? <div className="form-grid mechanism-detail">
        <Field label="旁人能看到的迹象"><Select value={s.cueLevel} options={[{ value: "none", label: "不给旁人提示" }, { value: "observable_cue", label: "留下可观察的现场迹象" }]} onChange={(cueLevel) => { settings.commit({ ...s, cueLevel }); }} /></Field>
        {s.cueLevel === "observable_cue" ? <Field label="迹象生成失败时"><Select value={s.cueOnFailure} options={[{ value: "first", label: "使用第一条可用迹象" }, { value: "omit", label: "略过迹象" }]} onChange={(cueOnFailure) => { settings.commit({ ...s, cueOnFailure }); }} /></Field> : null}
      </div> : null}
      {key === "adjudication" && m.adjudication ? <div className="form-grid mechanism-detail">
        <Field label="裁定公开程度"><Select value={s.reveal} options={[{ value: "outcome_only", label: "只公开结果" }, { value: "margin_band", label: "公开结果与成功程度" }, { value: "numbers", label: "公开具体数值" }]} onChange={(reveal) => { settings.commit({ ...s, reveal }); }} /></Field>
        <Field label="裁定规则" error={err.rulesEngine}><TextInput value={s.rulesEngine} onChange={(rulesEngine) => { settings.edit({ ...s, rulesEngine }); }} /></Field>
      </div> : null}
    </div>)}</div>
    <h3>方向与演出身份</h3>
    <div className="form-grid">
      <Field label="给故事的方向"><Select value={m.direction_kind} options={[{ value: "destination", label: "目的地：想让故事抵达哪里" }, { value: "obstacle", label: "障碍：角色要面对什么" }]} onChange={(direction_kind) => { custom({ direction_kind }); }} /></Field>
      <Field label="演出身份"><Select value={m.agent_persona_kind} options={[{ value: "character", label: "人物：从角色的角度行动" }, { value: "player", label: "玩家：像跑团玩家一样决策" }]} onChange={(agent_persona_kind) => { custom({ agent_persona_kind }); }} /></Field>
      <Field label="驱动席称呼" hint={`「${STORY_SETTINGS_SECTIONS.cast.label}」与舞台上驱动席显示的名字。`} error={m.driver_label.trim() ? undefined : "请填写称呼。"}><TextInput value={m.driver_label} onChange={(driver_label) => { auto.edit({ ...m, driver_label }); }} placeholder="导演 / GM" /></Field>
    </div>
  </section>;
}

function ModeSection({ channelId, settings }: { channelId: string; settings: AutoSave<SettingsDraft> }) {
  const q = usePermissions(channelId);
  return <QueryState q={q}>{(matrix) => <ModeForm channelId={channelId} matrix={matrix} settings={settings} />}</QueryState>;
}

// ---------------------------------------------------------------- 推演
function RehearsalSection({ settings }: { settings: AutoSave<SettingsDraft> }) {
  const policy = usePolicy().data;
  const globalParallel = typeof policy?.parallel_limit === "number" ? policy.parallel_limit : null;
  const globalQuote = policy?.quote_before_run !== false;
  const s = settings.value;
  const err = settingsErrors(s);
  const follow = (on: boolean) => `跟随全局（${on ? "开" : "关"}）`;
  return <section className="panel" onBlur={settings.flush}>
    <div className="section-heading"><h2>{STORY_SETTINGS_SECTIONS.rehearsal.label}</h2><SaveStatus state={settings.state} /></div>
    <div className="form-grid">
      <Field label="每次推演的默认轮数" hint="1–20 轮。" error={err.roundsDefault}><TextInput type="number" min={1} max={20} value={s.roundsDefault} onChange={(roundsDefault) => { settings.edit({ ...s, roundsDefault }); }} /></Field>
      <Field label="同时推进的故事线" hint={globalParallel === null ? "留空时跟随全局设置。" : `留空时跟随全局：最多 ${String(globalParallel)} 条。`} error={err.parallelLimit}><TextInput type="number" min={1} value={s.parallelLimit} placeholder={globalParallel === null ? "跟随全局" : `跟随全局（${String(globalParallel)}）`} onChange={(parallelLimit) => { settings.edit({ ...s, parallelLimit }); }} /></Field>
    </div>
    <h3>花费</h3>
    <div className="stack">
      <div>
        <Toggle checked={s.quoteBeforeRun ?? globalQuote} onChange={(quoteBeforeRun) => { settings.commit({ ...s, quoteBeforeRun }); }} label="推演前显示预估花费" description={s.quoteBeforeRun === null ? follow(globalQuote) : "本剧本单独设置。"} />
        {s.quoteBeforeRun === null ? null : <Button className="button-link" onClick={() => { settings.commit({ ...s, quoteBeforeRun: null }); }}>恢复跟随全局</Button>}
      </div>
      <Toggle checked={s.semanticConflicts} onChange={(semanticConflicts) => { settings.commit({ ...s, semanticConflicts }); }} label="语义冲突检查" description="找出措辞不同但含义矛盾的设定，会产生额外调用花费。" />
      <Toggle checked={s.voiceAuto} onChange={(voiceAuto) => { settings.commit({ ...s, voiceAuto }); }} label="新内容自动配音" description="旁白、台词与动作写到稿纸后自动配音，按字数计费。声线在世界页的「声线」分页里设置。" />
    </div>
    <h3>故事诊断提醒</h3>
    <div className="form-grid">
      <Field label="伏笔多少幕未回收时提醒" error={err.suspensionThreshold}><TextInput type="number" min={1} value={s.suspensionThreshold} onChange={(suspensionThreshold) => { settings.edit({ ...s, suspensionThreshold }); }} /></Field>
      <Field label="设定多少幕未被用到时提醒" error={err.deadFactThreshold}><TextInput type="number" min={1} value={s.deadFactThreshold} onChange={(deadFactThreshold) => { settings.edit({ ...s, deadFactThreshold }); }} /></Field>
    </div>
    <p className="muted">运行引擎在<Link to={globalSettingsPath("agents")}>{APP_MODULES.settings.label} · {GLOBAL_SETTINGS_SECTIONS.agents.label}</Link>里配置；每个 Agent 怎么演，在「{STORY_SETTINGS_SECTIONS.cast.label}」里逐个调整。</p>
  </section>;
}

// ---------------------------------------------------------------- 页面
function SettingsBody({ channel, settings, section }: { channel: ChannelSummary; settings: ChannelSettings; section: SettingsSection }) {
  const auto = useSettingsAutoSave(channel.id, settings);
  const region = (key: SettingsSection) => ({ id: `channel-settings-${key}`, className: "channel-settings-section", hidden: section !== key, role: "region", "aria-labelledby": `channel-settings-nav-${key}` });
  // 各分区一直挂着：切分区不丢正在输入的内容（失焦时已自动保存）。
  return <div className="settings-content">
    <div {...region("basic")}><BasicSection channel={channel} /></div>
    <div {...region("mode")}><ModeSection channelId={channel.id} settings={auto} /></div>
    <div {...region("cast")}><CastSection channelId={channel.id} worldId={channel.world_id} /></div>
    <div {...region("rehearsal")}><RehearsalSection settings={auto} /></div>
    <div {...region("appearance")}><StoryThemePanel channelId={channel.id} /></div>
  </div>;
}

export function ChannelSettingsPage() {
  const { channelId } = useChannelScope();
  const [params, setParams] = useSearchParams();
  const raw = params.get("section") ?? "";
  const section = SETTINGS_SECTIONS.find((item) => item.key === raw)?.key ?? LEGACY_SECTIONS[raw] ?? "basic";
  const showSection = (nextSection: SettingsSection) => {
    setParams((current) => {
      const next = new URLSearchParams();
      if (nextSection !== "basic") next.set("section", nextSection);
      const member = current.get("member");
      if (nextSection === "cast" && member) next.set("member", member);
      return next;
    });
  };
  const channel = useChannel(channelId);
  const settings = useChannelSettings(channelId);
  return <main className="page channel-settings-page">
    <header className="page-header"><h1>{STORY_MODULES.settings.label}</h1></header>
    <div className="settings-layout">
      <SectionNav label="剧本设置分区" value={section} onChange={showSection} items={SETTINGS_SECTIONS.map((item) => ({ ...item, id: `channel-settings-nav-${item.key}`, controls: `channel-settings-${item.key}` }))} />
      <QueryState q={channel}>{(ch) => <QueryState q={settings}>{(s) => <SettingsBody channel={ch} settings={s} section={section} />}</QueryState>}</QueryState>
    </div>
  </main>;
}
