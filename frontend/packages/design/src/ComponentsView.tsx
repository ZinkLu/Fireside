import { DocumentEditor } from "@fireside/editor";
import { MODULE_THEME_PRESETS } from "@fireside/theme";
import {
  Action,
  ActionRow,
  Avatar,
  Banner,
  Button,
  CalcCue,
  CharacterSelectHeader,
  CharacterSelectStage,
  CharacterSpotlight,
  Checkbox,
  Collapsible,
  Combobox,
  D20Emblem,
  Dialog,
  DieCanvas,
  DieIcon,
  Disclosure,
  DraftLine,
  Drawer,
  EmptyState,
  EndedDockStrip,
  ExternalLink,
  Field,
  FilePicker,
  FloatingPanel,
  FollowLatestCue,
  GameList,
  GameRow,
  HeroBlock,
  HeroCallout,
  HeroCastItem,
  HeroCastList,
  HoverCard,
  Icon,
  LAUNCH_TRANSITION_TIMING,
  LaunchBar,
  LaunchTransitionOverlay,
  launchTransitionVars,
  LineupDivider,
  LineupPip,
  List,
  LobbyHero,
  Menu,
  ModuleCard,
  ModuleGrid,
  MotionCard,
  MultiCheck,
  Narration,
  PageHeader,
  PanelSection,
  PlayerComposerBox,
  RadioGroup,
  RollCard,
  RollPromptCard,
  RollStageOverlay,
  SceneCue,
  SearchField,
  SeatCard,
  SeatList,
  SectionHeader,
  SectionNav,
  Segmented,
  Select,
  Speech,
  StageCue,
  StateChangeChip,
  StateChangeCluster,
  SurfaceTray,
  Table,
  TableDockCard,
  TableDockStatus,
  TablePlaybackCard,
  TablePlaybackNotice,
  Tabs,
  Tag,
  TextArea,
  TextInput,
  ThemeScope,
  ThinkingCue,
  Toggle,
  useRollStage,
  type IconName,
  type IconWeight,
  type LaunchOrigin,
  type LaunchTransitionPhase,
  type RollData,
  type RollStageEntry,
} from "@fireside/ui";
import { glyphNames } from "@fireside/ui/glyphs";
import { useEffect, useState } from "react";
import { EditorKitSection } from "./EditorKitSection";
import { PREVIEW_ROLL_PRESETS, type PreviewRollFormula } from "./tablePreviewData";

type DockPreviewMode = "idle" | "myTurn" | "reading" | "typing" | "roll" | "waiting" | "error" | "ended";

const DOCK_PREVIEW_OPTIONS: readonly { readonly value: DockPreviewMode; readonly label: string }[] = [
  { value: "idle", label: "等下一步" },
  { value: "myTurn", label: "轮到你" },
  { value: "reading", label: "未读推进" },
  { value: "typing", label: "打字保护" },
  { value: "roll", label: "待掷骰" },
  { value: "waiting", label: "安静等待" },
  { value: "error", label: "报错重试" },
  { value: "ended", label: "已结束" },
];

const STREAM_CHUNKS = [
  "炭盆里的余烬",
  "轻轻爆出",
  "一星**火花**。",
  "门外的*风雪*",
  "还没停，",
  "桌上的`1d20`",
  "已经稳稳停在",
  "最亮的那一面",
  "——",
  "故事现在",
  "交到你的手里。",
] as const;

const EDITOR_SAMPLE =
  "# 雪夜留灯\n\n**春风亭**的大门被人撞开，哑仆从雪地里跌了进来。\n\n- 雪一直下到`三更`\n- 后院的门闩仍在原处";

const RULE_OPTIONS = [
  { value: "", label: "无规则" },
  { value: "dnd5e_srd", label: "D&D 5e SRD" },
  { value: "freeform", label: "自由叙事" },
] as const;

const ICON_COMPARE_SAMPLES: readonly {
  readonly key: IconName;
  readonly label: string;
}[] = [
  { key: "home", label: "首页" },
  { key: "book", label: "模组" },
  { key: "quill", label: "创作" },
  { key: "users", label: "在场" },
  { key: "spark", label: "助手" },
  { key: "palette", label: "主题" },
  { key: "sliders", label: "规范" },
  { key: "send", label: "发言" },
];

const ALL_ICONS: readonly IconName[] = [...glyphNames, "flame", "d10", "dice"];

interface SkillRow {
  readonly id: string;
  readonly name: string;
  readonly stat: string;
  readonly level: number;
  readonly base: number;
  readonly status: "trained" | "standard";
}

const SKILL_ROWS: readonly SkillRow[] = [
  { id: "s1", name: "交涉谈判", stat: "魅力 7", level: 6, base: 13, status: "trained" },
  { id: "s2", name: "觉察洞察", stat: "智力 6", level: 6, base: 12, status: "trained" },
  { id: "s3", name: "街头门道", stat: "镇定 8", level: 5, base: 13, status: "trained" },
  { id: "s4", name: "载具驾驶", stat: "反应 7", level: 4, base: 11, status: "standard" },
];

const CLUE_LIST = [
  { id: "c1", title: "半张炭画", note: "木板上的炭画缺了半边" },
  { id: "c2", title: "后院的门闩", note: "门内的横闩留有新鲜划痕" },
  { id: "c3", title: "门上的封条", note: "封条已被撕开" },
];

export function ComponentsView() {
  const [segment, setSegment] = useState<"scene" | "columns" | "thread">("scene");
  const [iconWeight, setIconWeight] = useState<IconWeight>("regular");
  const [tab, setTab] = useState<"play" | "cast" | "clues">("play");
  const [sectionKey, setSectionKey] = useState<"services" | "models" | "appearance" | "usage">("services");
  const [text, setText] = useState("柳残阳");
  const [monoText, setMonoText] = useState("CF-07B");
  const [seatCount, setSeatCount] = useState("4");
  const [bio, setBio] = useState("落魄刀客，刀柄上刻着一个「活」字。");
  const [search, setSearch] = useState("");
  const [rule, setRule] = useState("");
  const [modelCombo, setModelCombo] = useState("claude-sonnet-4");
  const [checked, setChecked] = useState(true);
  const [multiTags, setMultiTags] = useState<string[]>(["cyberpunk", "mystery"]);
  const [enabled, setEnabled] = useState(true);
  const [owner, setOwner] = useState<"me" | "ai" | "friend">("me");
  const [pickFocus, setPickFocus] = useState<"gm" | "c1" | "c2">("c1");
  const [pickMine, setPickMine] = useState<"gm" | "c1" | "c2" | null>("c1");
  const [pickOpen, setPickOpen] = useState<"c1" | "c2" | null>(null);
  const [secondToggle, setSecondToggle] = useState(false);
  const [focusDemo, setFocusDemo] = useState(false);
  const [gmMode, setGmMode] = useState("ai");
  const [pickedFile, setPickedFile] = useState<File | null>(null);
  const [editorText, setEditorText] = useState(EDITOR_SAMPLE);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [panelOpen, setPanelOpen] = useState(false);
  const [streamKey, setStreamKey] = useState(1);
  const [streamHoldLive, setStreamHoldLive] = useState(false);
  const [streamText, setStreamText] = useState("");
  const [streamFeeding, setStreamFeeding] = useState(true);
  const [dockSpeech, setDockSpeech] = useState("");
  const [dockAction, setDockAction] = useState("");
  const [dockMode, setDockMode] = useState<DockPreviewMode>("myTurn");
  const [dockAway, setDockAway] = useState(false);
  const [dockPlaybackStep, setDockPlaybackStep] = useState(2);
  const [dieReplay, setDieReplay] = useState(1);
  const [rollPreset, setRollPreset] = useState<PreviewRollFormula>("1d20+4");
  const [playgroundEntries, setPlaygroundEntries] = useState<readonly RollStageEntry[]>([]);
  const [launchPreview, setLaunchPreview] = useState<{ phase: LaunchTransitionPhase; origin: LaunchOrigin } | null>(null);

  const demoRollStage = useRollStage({
    viewKey: "components-gallery",
    liveRolls: playgroundEntries,
  });

  const activeRollPreset = PREVIEW_ROLL_PRESETS.find((item) => item.value === rollPreset) ?? PREVIEW_ROLL_PRESETS[0];

  const latestPlaygroundRoll = playgroundEntries.at(-1)?.roll ?? {
    actor: "白小楼",
    reason: "察看后院门闩",
    formula: "1d20+4",
    dice: [14],
    value: 18,
    target: 13,
    comparator: ">=" as const,
    success: true,
  };

  const latestPlaygroundId = playgroundEntries.at(-1)?.id ?? "wb-roll-playground-initial";

  const latestEntryIdFor = (targetElementId: string): string | undefined => {
    for (let i = playgroundEntries.length - 1; i >= 0; i -= 1) {
      if (playgroundEntries[i].targetElementId === targetElementId) return playgroundEntries[i].id;
    }

    return undefined;
  };

  const enqueueGalleryRoll = (roll: RollData, targetElementId = "wb-roll-playground-card") => {
    const id = `gallery-roll-${String(Date.now())}-${String(Math.floor(Math.random() * 999))}`;
    setPlaygroundEntries((prev) => [...prev.slice(-12), { id, actor: roll.actor, roll, targetElementId }]);
  };

  useEffect(() => {
    if (!launchPreview) return;

    if (launchPreview.phase === "expanding") {
      const timer = window.setTimeout(() => {
        setLaunchPreview((prev) => (prev ? { ...prev, phase: "revealing" } : null));
      }, LAUNCH_TRANSITION_TIMING.expandMs + LAUNCH_TRANSITION_TIMING.settleMs);

      return () => { window.clearTimeout(timer); };
    }

    if (launchPreview.phase === "revealing") {
      const timer = window.setTimeout(() => { setLaunchPreview(null); }, LAUNCH_TRANSITION_TIMING.revealMs);

      return () => { window.clearTimeout(timer); };
    }
  }, [launchPreview]);

  useEffect(() => {
    if (window.location.hash !== "#icons") return;

    const frame = requestAnimationFrame(() => {
      void document.fonts.ready.then(() => {
        if (window.location.hash === "#icons") document.getElementById("icons")?.scrollIntoView();
      });
    });

    return () => { cancelAnimationFrame(frame); };
  }, []);

  useEffect(() => {
    let idx = 0;
    let timer = 0;

    const feedNext = () => {
      if (idx >= STREAM_CHUNKS.length) {
        setStreamFeeding(false);

        return;
      }

      const chunk = STREAM_CHUNKS[idx];
      idx += 1;
      setStreamText((prev) => prev + chunk);
      const pause = /[。——]/.test(chunk) ? 260 : /[，]/.test(chunk) ? 160 : 95;
      timer = window.setTimeout(feedNext, pause);
    };

    timer = window.setTimeout(feedNext, 60);

    return () => { window.clearTimeout(timer); };
  }, [streamKey]);

  const replayStream = () => {
    setStreamText("");
    setStreamFeeding(true);
    setStreamKey((k) => k + 1);
  };

  return (
    <>
      {launchPreview?.phase === "revealing" ? <div className="fs-launch-backdrop" aria-hidden="true" /> : null}
      <div
        className={launchPreview?.phase === "revealing" ? "wb-spec-stack fs-launch-host is-revealing" : "wb-spec-stack"}
        style={launchPreview?.phase === "revealing" ? launchTransitionVars(launchPreview.origin) : undefined}
      >
      <div className="wb-section-head">
        <div>
          <h1>组件库</h1>
        </div>
      </div>

      {/* 01 · Buttons, links, and menus */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>按钮、链接与操作菜单</h2>
          <small>Button · ExternalLink · Menu</small>
        </header>
        <div className="wb-comp-grid">
          <MotionCard interactive={false} className="wb-comp-card">
            <h3>按钮变体与状态</h3>
            <div className="wb-row">
              <Button variant="primary">
                <Icon name="flame" size={15} />
                主要动作
              </Button>
              <Button>次要按钮</Button>
              <Button variant="ghost">幽灵按钮</Button>
              <Button variant="danger">危险操作</Button>
            </div>
            <div className="wb-row">
              <Button size="sm" variant="primary">小号 SM</Button>
              <Button size="sm">小号次要</Button>
              <Button size="lg" variant="primary" cost="约 ¥0.04">大号 LG · 带费用</Button>
            </div>
            <div className="wb-row">
              <Button icon aria-label="新建"><Icon name="plus" size={16} /></Button>
              <Button icon variant="ghost" aria-label="更多"><Icon name="more" size={16} /></Button>
              <Button loading>执行中</Button>
              <Button disabledReason="需要先选择至少一位角色">禁用态</Button>
            </div>
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <h3>下拉菜单与站外链接</h3>
            <div className="wb-row">
              <Menu
                label="模组操作"
                items={[
                  { key: "copy", label: "复制邀请链接", onSelect: () => undefined },
                  { key: "export", label: "导出模组包", onSelect: () => undefined },
                  { key: "archive", label: "归档这一局", danger: true, onSelect: () => undefined },
                ]}
              >
                打开操作菜单
                <Icon name="chevron" size={14} />
              </Menu>
              <ExternalLink href="https://example.com">查看规则原文</ExternalLink>
            </div>
            <p className="wb-spec-note">
              主操作用实心主题色。次要操作用中性底，危险操作用红色标识。
            </p>
          </MotionCard>
        </div>
      </section>

      {/* 02 · Tags, banners, and empty states */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>标签徽章、横幅反馈与空状态</h2>
          <small>Tag · Banner · EmptyState</small>
        </header>
        <div className="wb-comp-grid">
          <MotionCard interactive={false} className="wb-comp-card">
            <h3>全套标签语气（Tag Tones）</h3>
            <div className="wb-row">
              <Tag>默认 muted</Tag>
              <Tag tone="outline">描边 outline</Tag>
              <Tag tone="accent">炉火 accent</Tag>
              <Tag tone="new">反白 new</Tag>
              <Tag tone="success">成功 success</Tag>
              <Tag tone="warning">提醒 warning</Tag>
              <Tag tone="danger">危险 danger</Tag>
              <Tag tone="private">私密 private</Tag>
            </div>
            <div style={{ display: "grid", gap: "var(--space-2)" }}>
              <Banner tone="info">常态提示横幅：发邀请链接给朋友，朋友打开即可入座。</Banner>
              <Banner tone="success">成功横幅：已保存第 2 版模组，旧局内容不受影响。</Banner>
              <Banner tone="warning">提醒横幅：还有 1 位受邀朋友尚未入座，可先由 AI 暂代。</Banner>
              <Banner tone="danger">错误横幅：未能连接到服务，已保留你刚输入的草稿。</Banner>
            </div>
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <h3>空状态（EmptyState）</h3>
            <EmptyState
              tone="invite"
              icon="book"
              title="书架上还空着。"
              hint="从示例模组开一局，或者在工坊写下你的第一个世界。"
              action={<Button variant="primary" size="sm">前往工坊</Button>}
            />
            <EmptyState
              tone="quiet"
              icon="mail"
              title="静悄悄的。"
              hint="只有你与 GM 能看到这里的消息。"
            />
          </MotionCard>
        </div>
      </section>

      {/* 03 · Navigation, segmented controls, tabs, and disclosures */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>导航、分段与折叠结构</h2>
          <small>Segmented · Tabs · SectionNav · Collapsible · Disclosure</small>
        </header>
        <div className="wb-comp-grid">
          <MotionCard interactive={false} className="wb-comp-card">
            <h3>分段控件与标签页</h3>
            <Segmented<"scene" | "columns" | "thread">
              aria-label="牌桌布局"
              value={segment}
              onChange={setSegment}
              options={[
                { value: "scene", label: "画面剧场" },
                { value: "columns", label: "三栏围读" },
                { value: "thread", label: "对话串" },
              ]}
            />
            <Segmented<"me" | "ai" | "friend">
              aria-label="座位归属"
              block
              value={owner}
              onChange={setOwner}
              options={[
                { value: "me", label: "由我扮演", you: true },
                { value: "ai", label: "AI 补位" },
                { value: "friend", label: "留给朋友" },
              ]}
            />
            <Tabs<"play" | "cast" | "clues">
              value={tab}
              onChange={setTab}
              items={[
                { key: "play", label: "演出记录" },
                { key: "cast", label: "在场人物" },
                { key: "clues", label: "我所知" },
              ]}
            >
              <p style={{ margin: "var(--space-3) 0 0", color: "var(--text-2)", fontSize: 13.5 }}>
                当前激活分页：<code>{tab}</code>（支持键盘左右方向键切换）。
              </p>
            </Tabs>
            <Collapsible summary="Collapsible 折叠面板" defaultOpen>
              <p style={{ margin: 0, color: "var(--text-2)", fontSize: 13.5 }}>
                用于收纳次要配置项、高级参数与长段规则附录。
              </p>
            </Collapsible>
            <Disclosure label="Disclosure 轻量展开项">
              <p style={{ margin: "var(--space-2) 0 0", color: "var(--text-3)", fontSize: 13 }}>
                原生 details/summary 语义，保留无障碍展开行为。
              </p>
            </Disclosure>
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <h3>分组侧导航（SectionNav）</h3>
            <SectionNav<"services" | "models" | "appearance" | "usage">
              label="设置分区"
              value={sectionKey}
              onChange={setSectionKey}
              items={[
                { key: "services", group: "服务与引擎", label: "服务地址与密钥", description: "配置连接与凭证" },
                { key: "models", group: "服务与引擎", label: "默认分配", description: "为不同角色指定偏好" },
                { key: "appearance", group: "通用", label: "个人偏好", description: "称呼、头像与语言" },
                { key: "usage", group: "通用", label: "用量与花费", description: "近期调用次数与费用" },
              ]}
            />
          </MotionCard>
        </div>
      </section>

      {/* 04 · Form and selection controls */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>完整表单与选择控件</h2>
          <small>SearchField · Field · TextInput · NumberInput · TextArea · Select · Combobox · Checkbox · MultiCheck · RadioGroup · Toggle · FilePicker</small>
        </header>
        <div className="wb-comp-grid">
          <MotionCard interactive={false} className="wb-comp-card">
            <h3>文本输入、搜索与下拉</h3>
            <SearchField value={search} onChange={setSearch} label="检索文档" placeholder="搜人物、地点或线索…" />
            <Field label="角色名" hint="会显示在牌桌台词与座位条上">
              <TextInput value={text} onChange={setText} />
            </Field>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "var(--space-3)" }}>
              <Field label="等宽编码（Mono）">
                <TextInput value={monoText} onChange={setMonoText} className="fs-input--mono" />
              </Field>
              <Field label="错误校验态" error="编号格式不完整">
                <TextInput value="CF-?" onChange={() => undefined} aria-invalid />
              </Field>
            </div>
            <Field label="规则系统（Select）">
              <Select value={rule} onChange={setRule} options={[...RULE_OPTIONS]} />
            </Field>
            <Field label="可输可选（Combobox）">
              <Combobox
                value={modelCombo}
                onChange={setModelCombo}
                aria-label="选择或输入项"
                options={[
                  { value: "claude-sonnet-4", label: "Sonnet 4", description: "均衡叙事与速度" },
                  { value: "gemini-2.5-pro", label: "Gemini 2.5 Pro", description: "长记忆与复杂推理" },
                  { value: "gpt-4.1", label: "GPT-4.1", description: "稳定结构化裁定" },
                ]}
              />
            </Field>
            <Field label="多行文本（TextArea）">
              <TextArea value={bio} onChange={setBio} rows={2} />
            </Field>
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <h3>勾选、开关、单选组与文件上传</h3>
            <Field label="座位数量">
              <TextInput type="number" min={1} max={8} value={seatCount} onChange={setSeatCount} />
            </Field>
            <Checkbox checked={checked} onChange={setChecked} label="开局自动附带世界公开知识" />
            <Field label="题材标签（MultiCheck）" group>
              <MultiCheck
                value={multiTags}
                onChange={setMultiTags}
                options={[
                  { value: "cyberpunk", label: "赛博朋克" },
                  { value: "mystery", label: "密室悬疑" },
                  { value: "wuxia", label: "古龙武侠" },
                  { value: "scifi", label: "近未来科幻" },
                ]}
              />
            </Field>
            <div className="wb-row" style={{ justifyContent: "space-between", padding: "var(--space-1) 0" }}>
              <Toggle checked={enabled} onChange={setEnabled} label="启用柔和炉火氛围光" />
              <Toggle checked={secondToggle} onChange={setSecondToggle} label="关闭态对比" />
            </div>
            <RadioGroup
              aria-label="主持方式"
              value={gmMode}
              onChange={setGmMode}
              options={[
                {
                  value: "ai",
                  label: (
                    <>
                      <strong>AI 主持</strong>
                      <small style={{ display: "block" }}>随时开局，实时推演叙述与规则裁定</small>
                    </>
                  ),
                },
                {
                  value: "human",
                  label: (
                    <>
                      <strong>我来担任 GM</strong>
                      <small style={{ display: "block" }}>自己掌控节奏、私信透露与检定难度</small>
                    </>
                  ),
                },
              ]}
            />
            <FilePicker
              label="导入模组包或立绘素材"
              hint="支持 .fireside / .md / .png / .webp"
              value={pickedFile}
              onChange={setPickedFile}
            />
          </MotionCard>
        </div>
      </section>

      {/* 05 · Tables and lists */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>表格与结构化列表</h2>
          <small>Table · List</small>
        </header>
        <div className="wb-comp-grid">
          <MotionCard interactive={false} className="wb-comp-card">
            <h3>数据表格（Table）</h3>
            <Table<SkillRow>
              rows={[...SKILL_ROWS]}
              rowKey={(r) => r.id}
              columns={[
                { key: "name", header: "技能", render: (r) => <strong>{r.name}</strong> },
                { key: "stat", header: "关联属性", render: (r) => r.stat },
                { key: "level", header: "等级", render: (r) => `+${String(r.level)}` },
                { key: "base", header: "基准值", render: (r) => <strong>{r.base}</strong> },
                { key: "status", header: "倾向", render: (r) => <Tag tone={r.status === "trained" ? "accent" : undefined}>{r.status === "trained" ? "擅长" : "常规"}</Tag> },
              ]}
            />
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <h3>分隔行列表（List）</h3>
            <List
              items={[...CLUE_LIST]}
              itemKey={(item) => item.id}
              render={(item) => (
                <div className="wb-row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
                  <div>
                    <strong style={{ display: "block", fontSize: 14 }}>{item.title}</strong>
                    <small>{item.note}</small>
                  </div>
                  <Tag>线索</Tag>
                </div>
              )}
            />
          </MotionCard>
        </div>
      </section>

      {/* 06 · Card elevation, obsidian trays, and paper props */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>卡片层级、嵌套托盘与实体纸面</h2>
          <small>SurfaceTray · MotionCard · Private Reveal · Paper Prop</small>
        </header>
        <div className="wb-comp-grid">
          <div>
            <SurfaceTray>
              <MotionCard bloom={focusDemo} className="fs2-tray-row is-clickable">
                <span className="fs2-row-icon-circle is-accent">
                  <Icon name="d10" size={18} />
                </span>
                <div className="fs2-tray-row-body">
                  <div className="fs2-tray-row-head">
                    <strong>柳残阳</strong>
                    <Tag tone="accent">待检定</Tag>
                  </div>
                  <p className="fs2-tray-row-sub">拦住来人，听哑仆说完</p>
                </div>
                <span className="fs2-tray-time">现在</span>
              </MotionCard>
              {!focusDemo ? (
                <MotionCard className="fs2-tray-row is-clickable">
                  <span className="fs2-row-icon-circle">
                    <Icon name="mail" size={17} />
                  </span>
                  <div className="fs2-tray-row-body">
                    <div className="fs2-tray-row-head">
                      <strong>GM 私密透露</strong>
                      <Tag tone="private">仅你可见</Tag>
                    </div>
                    <p className="fs2-tray-row-sub">哑仆把半张炭画交给了你</p>
                  </div>
                  <span className="fs2-tray-time">2m</span>
                </MotionCard>
              ) : null}
              <MotionCard interactive={false} className="fs2-focus-bar">
                <div className="fs2-focus-bar-left">
                  <span className="fs2-row-icon-circle" style={{ width: 30, height: 30 }}>
                    <Icon name="flame" size={14} />
                  </span>
                  <strong style={{ fontSize: 13.5 }}>专注折叠示范</strong>
                </div>
                <Toggle checked={focusDemo} onChange={setFocusDemo} />
              </MotionCard>
            </SurfaceTray>
          </div>

          <div style={{ display: "grid", gap: "var(--space-4)" }}>
            <div className="wb-reveal-card">
              <header>
                <Icon name="eye" size={15} />
                <span>GM · 私密透露卡片（Private Surface）</span>
              </header>
              <p>只有对应座位能看到的线索与暗骰裁定，以克制暗紫底与低透明细边与公屏叙事区分。</p>
              <footer>已自动收录至「我所知」</footer>
            </div>

            <div className="wb-paper-card">
              <h4>纸面道具卡</h4>
              <p>残页 CF-07B。纸上有炭迹，背面写着「从后院进」。</p>
              <small>--paper / --paper-ink / --shadow-paper，跨主题保持纸质讲义质感</small>
            </div>
          </div>
        </div>
      </section>

      {/* 07 · Dialogs, drawers, and floating panels */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>对话框、抽屉与浮动面板</h2>
          <small>Dialog · Drawer · FloatingPanel</small>
        </header>
        <div className="wb-comp-grid">
          <div className="wb-specimen-stage">
            <div className="fs-dialog" style={{ width: "100%", animation: "none" }}>
              <div className="fs-dialog__head">
                <h3 className="fs-dialog__title">保存模组新版本</h3>
                <Button icon size="sm" variant="ghost" aria-label="关闭示例">
                  <Icon name="close" size={16} />
                </Button>
              </div>
              <div className="fs-dialog__body">
                <p>保存固定版本后，新开的一局将使用这套内容，正在进行中的旧局不会受到影响。</p>
              </div>
              <div className="fs-dialog__foot">
                <Button size="sm">取消</Button>
                <Button size="sm" variant="primary">确认保存 v2.2</Button>
              </div>
            </div>
            <div style={{ marginTop: "var(--space-3)" }}>
              <Button
                size="sm"
                onClick={() => {
                  setDialogOpen(true);
                }}
              >
                打开真实 Dialog（含遮罩与入场）
              </Button>
            </div>
          </div>

          <div className="wb-specimen-stage">
            <div
              style={{
                borderRadius: "var(--radius-lg)",
                border: "1px solid var(--line)",
                background: "var(--bg-overlay)",
                boxShadow: "var(--shadow-dialog)",
                overflow: "hidden",
              }}
            >
              <div className="fs-drawer__head" style={{ padding: "var(--space-3) var(--space-3) var(--space-2) var(--space-4)", borderBottom: "1px solid var(--line-subtle)" }}>
                <h2 style={{ fontSize: 16 }}>抽屉标本 · 随身人物文档</h2>
                <Button icon size="sm" variant="ghost" aria-label="关闭抽屉示例">
                  <Icon name="close" size={16} />
                </Button>
              </div>
              <div style={{ padding: "var(--space-4) var(--space-4)", display: "grid", gap: "var(--space-2)" }}>
                <p style={{ margin: 0, fontSize: 13.5, color: "var(--text-2)" }}>
                  用于窄屏牌桌、侧边人物文档、私信和创作助手，右侧滑入并支持键盘 Esc 关闭。
                </p>
                <div className="wb-row">
                  <Tag tone="success">HP 32/35</Tag>
                  <Tag>护甲 SP 11</Tag>
                  <Tag tone="accent">幸运 5/7</Tag>
                </div>
              </div>
            </div>
            <div className="wb-row" style={{ marginTop: "var(--space-3)" }}>
              <Button
                size="sm"
                onClick={() => {
                  setDrawerOpen(true);
                }}
              >
                打开真实 Drawer（右侧滑入）
              </Button>
              <Button size="sm" onClick={() => { setPanelOpen(true); }}>打开浮动面板</Button>
            </div>
          </div>
        </div>
      </section>

      {/* 08 · Lobby and tabletop roster components */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>大厅与跑团座位组件</h2>
          <small>PageHeader · LobbyHero · GameRow · ModuleCard · Avatar · SeatCard · PanelSection</small>
        </header>

        <MotionCard interactive={false} className="wb-comp-card">
          <PageHeader
            title="大厅"
            meta="2 局进行中"
          />
          <LobbyHero
            meta={<><Icon name="clock" size={13} />雪夜三更</>}
            eyebrow="春风亭"
            title="雪夜大堂"
            coverTitle="春风亭·雪夜刀"
            subtitle={<><Icon name="world" size={14} /><span>春风亭·雪夜刀</span><span>·</span><span>AI 主持</span></>}
            excerptSpeaker="柳残阳"
            excerpt="「先把门关上，让他把这幅炭画画完。」"
            action={<Button variant="primary" size="lg">继续这一局<Icon name="arrow" size={16} /></Button>}
            aside={
              <>
                <HeroBlock title="在场人物" meta={3}>
                  <HeroCastList>
                    <HeroCastItem name="柳残阳" avatar={<Avatar name="柳残阳" circle seatColor="var(--seat-1)" turn />} />
                    <HeroCastItem name="白小楼" avatar={<Avatar name="白小楼" circle seatColor="var(--seat-2)" />} />
                    <HeroCastItem name="苏晚晴" avatar={<Avatar name="苏晚晴" circle seatColor="var(--seat-3)" />} />
                  </HeroCastList>
                </HeroBlock>
                <HeroCallout icon="d10" label="D&D 5e" title="察看后院门闩" urgent />
              </>
            }
          />
        </MotionCard>

        <div className="wb-comp-grid">
          <MotionCard interactive={false} className="wb-comp-card">
            <SectionHeader title="头像与座位卡" meta="Avatar · SeatCard" level={3} />
            <div className="wb-row">
              <Avatar name="GM" tone="gm" />
              <Avatar name="柳残阳" seatColor="var(--seat-1)" turn />
              <Avatar name="白小楼" seatColor="var(--seat-2)" up />
              <Avatar name="苏晚晴" seatColor="var(--seat-3)" circle online />
              <Avatar name="哑仆" seatColor="var(--seat-4)" away />
            </div>
            <SeatList>
              <SeatCard
                compact
                highlight
                seatColor="var(--seat-1)"
                avatar={<Avatar name="柳残阳" seatColor="var(--seat-1)" size="lg" />}
                name="柳残阳"
                badge={<Tag tone="you">你</Tag>}
                subtitle="玩家 · 落魄刀客，刀柄上刻着一个「活」字"
                control={<Segmented aria-label="柳残阳扮演方式" value={owner} onChange={setOwner} options={[{ value: "me", label: "我", you: true }, { value: "ai", label: "AI" }, { value: "friend", label: "留给朋友" }]} />}
                secondary={owner === "ai" ? <ActionRow align="between"><span className="fs-seat-meta-label"><Icon name="sliders" size={13} />默认配置</span><Button size="sm" variant="ghost">调整</Button></ActionRow> : undefined}
              />
            </SeatList>
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <SectionHeader title="对局行、冒险卡与侧栏分节" meta="GameRow · ModuleCard · PanelSection" level={3} />
            <SurfaceTray density="compact">
              <GameList>
                <GameRow title="沉钟礼拜堂" meta="4 个座位 · AI 主持 · 38 条记录 · 刚刚" action={<Button size="sm" variant="primary">继续</Button>} />
                <GameRow status="ended" title="雪夜残局" meta="已结束 · 3 个座位 · 真人主持 · 92 条记录" action={<Button size="sm">回看</Button>} />
              </GameList>
            </SurfaceTray>
            <div style={{ height: 220 }}>
              <PanelSection title="最近对局" scroll>
                <GameList>
                  {["春风亭后院", "雪夜渡口", "古寺钟声", "山间茶棚", "雨中客栈"].map(title => (
                    <GameRow
                      key={title}
                      title={title}
                      status="ended"
                      meta="昨天"
                      renderMenuLink={body => (
                        <HoverCard content={() => (
                          <LobbyHero
                            compact
                            status="已结束"
                            title={title}
                            coverTitle={title}
                            subtitle="灯下"
                            excerpt="38 条记录 · AI 主持"
                            aside={<HeroBlock title="在场人物" meta={1}><HeroCastList><HeroCastItem name="柳残阳" avatar={<Avatar name="柳残阳" circle />} /></HeroCastList></HeroBlock>}
                          />
                        )}>
                          {trigger => <a {...trigger} href="#table-transcript">{body}</a>}
                        </HoverCard>
                      )}
                      menu={<Menu quiet label={`${title}的操作`} items={[{ key: "review", label: "回看", onSelect: () => { document.getElementById("table-transcript")?.scrollIntoView(); } }]} />}
                    />
                  ))}
                </GameList>
              </PanelSection>
            </div>
            <ModuleGrid>
              <ThemeScope theme={MODULE_THEME_PRESETS[0]}>
                <ModuleCard
                  title="春风亭·雪夜刀"
                  coverTitle="春风亭·雪夜刀"
                  description="暴雪封亭之夜，哑仆撞开大门，带进半张炭画与一桩旧案。"
                  actions={<><Button size="sm" variant="ghost">查看</Button><Button size="sm">开一局</Button></>}
                />
              </ThemeScope>
            </ModuleGrid>
            <PanelSection title="桌上操作" meta="PanelSection">
              <ActionRow>
                <Button size="sm">扮演路人</Button>
                <Button size="sm">本局计算器</Button>
                <Button size="sm">主持掷骰</Button>
              </ActionRow>
            </PanelSection>
          </MotionCard>
        </div>

        <MotionCard interactive={false} className="wb-comp-card">
          <SectionHeader title="选角开局组件" meta="CharacterSelect · CharacterSpotlight · LaunchBar" level={3} />
          <CharacterSelectHeader
            back={<Button size="sm" variant="ghost"><Icon name="back" size={14} />返回大厅</Button>}
            title="春风亭·雪夜刀"
            actions={
              <Button size="sm" variant="ghost"><Icon name="book" size={14} />故事背景</Button>
            }
          />
          <CharacterSelectStage
            seatColor={pickFocus === "gm" ? "var(--brass)" : pickFocus === "c1" ? "var(--seat-1)" : "var(--seat-2)"}
            picked={pickMine === pickFocus}
          >
            <CharacterSpotlight
              characterKey={pickFocus}
              emblem={pickFocus === "gm" ? "GM" : pickFocus === "c1" ? "柳" : "白"}
              emblemIcon={pickFocus === "gm" ? "quill" : undefined}
              crestVariant={pickFocus === "gm" ? "compass" : pickFocus === "c1" ? "ring" : "diamond"}
              seatColor={pickFocus === "gm" ? "var(--brass)" : pickFocus === "c1" ? "var(--seat-1)" : "var(--seat-2)"}
              counter={pickFocus === "gm" ? "GM" : pickFocus === "c1" ? "1 / 2" : "2 / 2"}
              onPrev={() => { setPickFocus(pickFocus === "gm" ? "c2" : pickFocus === "c1" ? "gm" : "c1"); }}
              onNext={() => { setPickFocus(pickFocus === "gm" ? "c1" : pickFocus === "c1" ? "c2" : "gm"); }}
              picked={pickMine === pickFocus}
              name={pickFocus === "gm" ? "GM" : pickFocus === "c1" ? "柳残阳" : "白小楼"}
              subtitle={pickFocus === "gm" ? undefined : pickFocus === "c1" ? "落魄刀客 · 旧刀" : "年轻剑客 · 问天剑"}
              description={
                pickFocus === "gm"
                  ? "讲述故事流转，演绎各方人物并裁定检定。"
                  : pickFocus === "c1"
                    ? "落魄刀客，刀柄上刻着一个「活」字。雪夜停在春风亭，本只想避过风雪，却撞见了旧案。"
                    : "提着半盏油灯的年轻账房，袖中藏着一页被雨渍晕开的账单。"
              }
              control={
                <Segmented
                  key={pickFocus}
                  aria-label="选角示例由谁来"
                  size="lg"
                  block
                  value={pickMine === pickFocus ? "me" : pickFocus !== "gm" && pickOpen === pickFocus ? "open" : "ai"}
                  options={
                    pickFocus === "gm"
                      ? [
                          { value: "ai", label: "AI 主持" },
                          { value: "me", label: "由我担任", you: true },
                        ]
                      : [
                          { value: "ai", label: "AI 扮演" },
                          { value: "me", label: "由我扮演", you: true },
                          { value: "open", label: "留给朋友" },
                        ]
                  }
                  onChange={(next) => {
                    if (next === "me") {
                      setPickMine(pickFocus);

                      if (pickFocus !== "gm" && pickOpen === pickFocus) setPickOpen(null);
                    } else if (next === "open" && pickFocus !== "gm") {
                      setPickOpen(pickFocus);

                      if (pickMine === pickFocus) setPickMine(null);
                    } else {
                      if (pickMine === pickFocus) setPickMine(null);

                      if (pickFocus !== "gm" && pickOpen === pickFocus) setPickOpen(null);
                    }
                  }}
                />
              }
            />

            <LaunchBar
              lineupLabel="切换人物"
              headline={
                pickMine === "gm"
                  ? "你担任 GM"
                  : pickMine === "c1"
                    ? "你扮演 柳残阳"
                    : pickMine === "c2"
                      ? "你扮演 白小楼"
                      : "旁观模式 · 未选角色"
              }
              tone={pickMine ? "ready" : "warn"}
              meta={
                pickMine === "gm"
                  ? "2 位 AI 角色"
                  : pickMine
                    ? "AI 主持 · 1 位 AI 同伴"
                    : "AI 主持 · 2 位 AI 角色"
              }
              lineup={
                <>
                  <LineupPip
                    label="查看 GM"
                    name="GM"
                    seatColor="var(--brass)"
                    active={pickFocus === "gm"}
                    ringTone={pickMine === "gm" ? "accent" : "default"}
                    badge={pickMine === "gm" ? <Icon name="check" size={10} weight="bold" /> : undefined}
                    onClick={() => { setPickFocus("gm"); }}
                  >
                    <Avatar name="GM" tone="gm" size="md" circle />
                  </LineupPip>
                  <LineupDivider />
                  <LineupPip
                    label="查看柳残阳"
                    name="柳残阳"
                    seatColor="var(--seat-1)"
                    active={pickFocus === "c1"}
                    ringTone={pickMine === "c1" ? "accent" : pickOpen === "c1" ? "dashed" : "default"}
                    badge={pickMine === "c1" ? <Icon name="check" size={10} weight="bold" /> : pickOpen === "c1" ? <Icon name="link" size={10} /> : undefined}
                    badgeTone={pickOpen === "c1" ? "muted" : "accent"}
                    onClick={() => { setPickFocus("c1"); }}
                  >
                    <Avatar name="柳残阳" seatColor="var(--seat-1)" size="md" circle away={pickOpen === "c1"} />
                  </LineupPip>
                  <LineupPip
                    label="查看白小楼"
                    name="白小楼"
                    seatColor="var(--seat-2)"
                    active={pickFocus === "c2"}
                    ringTone={pickMine === "c2" ? "accent" : pickOpen === "c2" ? "dashed" : "default"}
                    badge={pickMine === "c2" ? <Icon name="check" size={10} weight="bold" /> : pickOpen === "c2" ? <Icon name="link" size={10} /> : undefined}
                    badgeTone={pickOpen === "c2" ? "muted" : "accent"}
                    onClick={() => { setPickFocus("c2"); }}
                  >
                    <Avatar name="白小楼" seatColor="var(--seat-2)" size="md" circle away={pickOpen === "c2"} />
                  </LineupPip>
                </>
              }
              startLabel="开始这一局"
              onStart={(origin) => {
                setLaunchPreview({
                  phase: "expanding",
                  origin: origin ?? { x: window.innerWidth / 2, y: window.innerHeight / 2, size: 30 },
                });
              }}
            />
          </CharacterSelectStage>
        </MotionCard>
      </section>

      {/* 09 · Fireside tabletop-specific components */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>Fireside 跑团专属组件</h2>
          <small>Script · DraftLine · ThinkingCue · TableDockCard · SceneCue · StateChangeChip · RollCard · DieCanvas · DocumentEditor</small>
        </header>
        <div className="wb-comp-grid">
          <MotionCard interactive={false} className="wb-comp-card" id="table-transcript">
            <div className="wb-row" style={{ justifyContent: "space-between" }}>
              <h3>叙事排版与流式文字</h3>
              <div className="wb-row" style={{ gap: "var(--space-1)" }}>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-pressed={streamHoldLive}
                  onClick={() => {
                    setStreamHoldLive((v) => !v);
                  }}
                >
                  {streamHoldLive ? "结束等待" : "保持等待态"}
                </Button>
                <Button size="sm" variant="ghost" onClick={replayStream}>
                  <Icon name="refresh" size={14} />
                  重播流式
                </Button>
              </div>
            </div>
            <StageCue>场景转入 · 春风亭后院</StageCue>
            <Narration who="GM">{"雨点打在生锈的雨棚上，远处的**灯箱**发出*断续的电流声*。\n\n> 石阶尽头有人收起了伞。"}</Narration>
            <Action actor="柳残阳" seat="var(--seat-1)">把半张*炭画木板*摊在灯下</Action>
            <Speech speaker="柳残阳" seat="var(--seat-1)">
              先把门关上，让他把这幅**炭画**画完。
            </Speech>
            <div
              style={{
                minHeight: 82,
                padding: "var(--space-3) var(--space-4)",
                borderRadius: "var(--radius-sm)",
                border: "1px solid var(--line)",
                background: "var(--bg-panel)",
              }}
            >
              <DraftLine
                key={streamKey}
                field="narration"
                speaker="GM"
                text={streamText}
                live={streamFeeding || streamHoldLive}
              />
            </div>
            <ThinkingCue gm />
            <ThinkingCue name="柳残阳" />
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <div className="wb-row" style={{ justifyContent: "space-between" }}>
              <h3>3D 物理骰子（可拖拽旋转）</h3>
              <Button
                size="sm"
                variant="primary"
                onClick={() => {
                  setDieReplay((n) => n + 1);
                }}
              >
                <Icon name="refresh" size={14} />
                同时重掷
              </Button>
            </div>
            <div className="wb-dice-grid">
              {([4, 6, 8, 10, 12, 20] as const).map((sides) => (
                <div key={sides} className="wb-dice-cell">
                  <DieCanvas sides={sides} value={sides} rolling replayKey={dieReplay} size={96} inspectable />
                  <div className="wb-row" style={{ justifyContent: "center", gap: "var(--space-2)" }}>
                    <DieIcon sides={sides} size={16} />
                    <code>D{sides}</code>
                  </div>
                </div>
              ))}
            </div>
            <div
              className="wb-row"
              style={{
                justifyContent: "space-between",
                paddingTop: "var(--space-3)",
                borderTop: "1px solid var(--line-subtle)",
              }}
            >
              <small style={{ color: "var(--text-2)" }}>
                纯 CSS 3D 呼吸徽章（<code>D20Emblem</code>）
              </small>
              <div className="wb-row" style={{ gap: "var(--space-3)" }}>
                <span className="wb-row" style={{ gap: "var(--space-1)" }}>
                  <D20Emblem framed hoverable size={22} />
                  <small style={{ color: "var(--text-3)" }}>悬停呼吸</small>
                </span>
                <span className="wb-row" style={{ gap: "var(--space-1)" }}>
                  <D20Emblem framed breathing size={22} />
                  <small style={{ color: "var(--text-3)" }}>持续呼吸</small>
                </span>
                <span className="wb-row" style={{ gap: "var(--space-1)" }}>
                  <D20Emblem framed busy size={22} />
                  <small style={{ color: "var(--text-3)" }}>加载旋转</small>
                </span>
              </div>
            </div>
            <small style={{ color: "var(--text-3)" }}>
              支持鼠标按住拖拽查看每一面，松手自动复位；同时提供 <code>DieIcon</code> 内联图标与 <code>D20Emblem</code> 纯 CSS 立体徽章。
            </small>
          </MotionCard>
        </div>

        <div className="wb-comp-grid" style={{ marginTop: "var(--space-4)" }}>
          <MotionCard interactive={false} className="wb-comp-card">
            <h3>故事流结构项（SceneCue · StateChangeChip · CalcCue）</h3>
            <SceneCue title="第二幕 · 亭中对坐" meta="子时三刻" />
            <StateChangeCluster>
              <StateChangeChip owner="白小楼" label="体力" previous={28} value={24} privateHint="仅 白小楼 与 GM 可见" />
              <StateChangeChip label="亭内炭火" previous={1} value={2} />
              <StateChangeChip owner="白小楼" label="状态" value="警觉" />
              <StateChangeChip owner="白小楼" label="寒意" previous="刺骨" value={null} />
            </StateChangeCluster>
            <CalcCue
              reason="风雪夜潜行接近修正"
              code={"base = 15\nsnow_cover = 5\n{'result': base + snow_cover}"}
              result={{ result: 20 }}
              gmOnly
            />
          </MotionCard>

          <MotionCard interactive={false} className="wb-comp-card">
            <h3>检定卡与待掷骰提示（短按代掷 · 长按抓起手甩）</h3>
            <small style={{ color: "var(--text-3)" }}>
              切换下方骰式，<strong>短按</strong>按钮直接代掷，或<strong>长按拖出</strong>抓起 3D 骰子加速甩出（<code>1d7+1</code> 展示非标面数 3D 黑曜石棱面筹码，<code>1d100</code> 展示双 D10 百分骰，<code>1d20+1d4</code> 展示混合多面体）。
            </small>
            <div className="wb-row" style={{ flexWrap: "wrap", gap: "var(--space-2)" }}>
              {PREVIEW_ROLL_PRESETS.map((preset) => (
                <Button
                  key={preset.value}
                  size="sm"
                  variant={rollPreset === preset.value ? "primary" : undefined}
                  onClick={() => { setRollPreset(preset.value); }}
                >
                  {preset.label}
                </Button>
              ))}
            </div>
            <RollPromptCard
              who="你"
              formula={activeRollPreset.value}
              reason={activeRollPreset.reason}
              target={activeRollPreset.target}
              comparator={activeRollPreset.comparator}
              mode="mine"
              onRoll={() => { enqueueGalleryRoll(activeRollPreset.sample()); }}
              onGrabRoll={({ startX, startY }) => {
                demoRollStage.beginGrab({
                  id: `gallery-grab-${String(Date.now())}`,
                  formula: activeRollPreset.value,
                  actor: activeRollPreset.actor,
                  reason: activeRollPreset.reason,
                  target: activeRollPreset.target,
                  comparator: activeRollPreset.comparator,
                  startX,
                  startY,
                  onCommit: () => { enqueueGalleryRoll(activeRollPreset.sample()); },
                });
              }}
            />
            <div id="wb-roll-playground-card">
              <RollCard
                roll={latestPlaygroundRoll}
                staging={demoRollStage.isStaging(latestPlaygroundId)}
                landed={demoRollStage.landedId === latestPlaygroundId}
              />
            </div>
            <div className="wb-row" style={{ flexWrap: "wrap", gap: "var(--space-2)" }}>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  enqueueGalleryRoll(
                    { actor: "苏晚晴", reason: "闻茶辨毒", formula: "1d20+3", dice: [20], value: 23, target: 15, comparator: ">=", success: true },
                    "wb-roll-demo-crit",
                  );
                }}
              >
                演大成功
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  enqueueGalleryRoll(
                    { actor: "柳残阳", reason: "强行压制剑伤", formula: "1d20+1", dice: [1], value: 2, target: 12, comparator: ">=", success: false },
                    "wb-roll-demo-fumble",
                  );
                }}
              >
                演大失败
              </Button>
            </div>
            <div id="wb-roll-demo-crit">
              <RollCard
                roll={{ actor: "苏晚晴", reason: "闻茶辨毒", formula: "1d20+3", dice: [20], value: 23, target: 15, comparator: ">=", success: true }}
                staging={demoRollStage.active?.targetElementId === "wb-roll-demo-crit"}
                landed={demoRollStage.landedId !== null && demoRollStage.landedId === latestEntryIdFor("wb-roll-demo-crit")}
              />
            </div>
            <div id="wb-roll-demo-fumble">
              <RollCard
                roll={{ actor: "柳残阳", reason: "强行压制剑伤", formula: "1d20+1", dice: [1], value: 2, target: 12, comparator: ">=", success: false }}
                staging={demoRollStage.active?.targetElementId === "wb-roll-demo-fumble"}
                landed={demoRollStage.landedId !== null && demoRollStage.landedId === latestEntryIdFor("wb-roll-demo-fumble")}
              />
            </div>
            <RollCard
              roll={{ actor: "苏晚晴", reason: "暗中察觉异响（D100 双 D10）", formula: "1d100", dice: [47], value: 47, target: 65, comparator: "<=", success: true }}
            />
            <RollCard
              roll={{ actor: "白小楼", reason: "七星签卜吉凶（非标面数兜底）", formula: "1d7+1", dice: [5], value: 6, target: 5, comparator: ">=", success: true }}
            />
            <RollCard
              roll={{ actor: "霜夫人", reason: "松林潜行逼近后院", formula: "1d20+5", dice: [15], value: 20, target: 16, comparator: ">=", success: true, secret: true }}
            />
            <RollPromptCard who="白小楼" formula="1d20+4" reason="察看后院门闩" target={13} comparator=">=" mode="waiting" />
          </MotionCard>
        </div>

        <MotionCard interactive={false} className="wb-comp-card" style={{ marginTop: "var(--space-4)" }}>
          <h3>牌桌底部输入台与单焦点全态切换</h3>
          <div style={{ display: "grid", gap: "var(--space-3)" }}>
            <div className="wb-row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "var(--space-3)" }}>
              <Segmented<DockPreviewMode>
                aria-label="切换底部 Dock 状态"
                value={dockMode}
                options={DOCK_PREVIEW_OPTIONS}
                onChange={(next) => {
                  setDockMode(next);
                  setDockAway(false);

                  if (next === "typing" && !dockSpeech.trim()) {
                    setDockSpeech("先别急着动手，先听听院外动静");
                  }
                }}
              />
              <Toggle checked={dockAway} onChange={setDockAway} label="模拟上滑收起输入台" />
            </div>
            <div className="wb-dock-stage fs-col--main">
              <div className="wb-dock-stage__feed fs-read__col">
                <Speech speaker="苏晚晴" seat="var(--seat-3)">别动那壶凉茶。苦杏气藏在松烟底下，是三日断魂散的引子。</Speech>
                <Action actor="燕十三" seat="var(--seat-4)">指节抵住剑柄，抬眼扫过西窗外未曾被踩乱的半尺积雪。</Action>
              </div>
              <div
                className={`fs-dock${dockAway ? " is-away" : ""}`}
                aria-hidden={dockAway || undefined}
                inert={dockAway || undefined}
              >
                <div className="fs-dock__col">
                  <TableDockCard
                    ended={dockMode === "ended"}
                    myTurn={dockMode === "myTurn" || dockMode === "typing"}
                    rollMine={dockMode === "roll"}
                    playbackMode={dockMode === "reading"}
                    errorStrip={dockMode === "error" ? (
                      <TableDockStatus
                        tone="danger"
                        compact
                        message="没能接着往下写：AI 响应超时，请稍后重试"
                        action={<Button size="sm" onClick={() => { setDockMode("reading"); }}>继续重试</Button>}
                      />
                    ) : undefined}
                    playbackCard={dockMode === "reading" ? (
                      <TablePlaybackCard
                        title={dockPlaybackStep % 2 === 0 ? "苏晚晴" : "旁白"}
                        stepText={`${String(dockPlaybackStep)}/5`}
                        progress={dockPlaybackStep / 5}
                        ready
                        onAdvance={() => { setDockPlaybackStep((step) => (step >= 4 ? 1 : step + 1)); }}
                      />
                    ) : undefined}
                    notice={dockMode === "typing" ? (
                      <TablePlaybackNotice
                        title="燕十三"
                        stepText="2/4"
                        progress={0.5}
                        onAdvance={() => { setDockPlaybackStep((step) => (step >= 4 ? 1 : step + 1)); }}
                      />
                    ) : dockMode === "waiting" ? (
                      <TableDockStatus compact message="等柳残阳开口" />
                    ) : dockMode === "idle" ? (
                      <TableDockStatus
                        compact
                        message="故事在等下一步"
                        action={<Button size="sm" onClick={() => { setDockMode("reading"); }}>继续</Button>}
                      />
                    ) : undefined}
                    rollPrompt={dockMode === "roll" ? (
                      <RollPromptCard
                        who="你"
                        formula="1d20+4"
                        reason="察看后院门闩"
                        target={13}
                        comparator=">="
                        mode="mine"
                        primary
                        onRoll={() => {
                          setDockMode("idle");
                          enqueueGalleryRoll(PREVIEW_ROLL_PRESETS[0].sample());
                        }}
                        onGrabRoll={({ startX, startY }) => {
                          demoRollStage.beginGrab({
                            id: `gallery-dock-grab-${String(Date.now())}`,
                            formula: PREVIEW_ROLL_PRESETS[0].value,
                            actor: PREVIEW_ROLL_PRESETS[0].actor,
                            reason: PREVIEW_ROLL_PRESETS[0].reason,
                            target: PREVIEW_ROLL_PRESETS[0].target,
                            comparator: PREVIEW_ROLL_PRESETS[0].comparator,
                            startX,
                            startY,
                            onCommit: () => {
                              setDockMode("idle");
                              enqueueGalleryRoll(PREVIEW_ROLL_PRESETS[0].sample());
                            },
                          });
                        }}
                      />
                    ) : undefined}
                    composer={dockMode === "idle" || dockMode === "myTurn" || dockMode === "typing" || dockMode === "waiting" || dockMode === "error" ? (
                      <PlayerComposerBox
                        speakerName="白小楼"
                        seatColor="var(--seat-1)"
                        myTurn={dockMode === "myTurn" || dockMode === "typing"}
                        primary={dockMode === "myTurn"}
                        speech={dockSpeech}
                        action={dockAction}
                        onSpeechChange={setDockSpeech}
                        onActionChange={setDockAction}
                        onSkip={dockMode === "myTurn" ? () => { setDockMode("reading"); } : undefined}
                        sendDisabled={dockMode !== "myTurn" && dockMode !== "typing"}
                        sendTitle={dockMode !== "myTurn" && dockMode !== "typing" ? "等 GM 点到你再发言" : undefined}
                        onSubmit={() => {
                          setDockSpeech("");
                          setDockAction("");
                        }}
                      />
                    ) : undefined}
                    endedStrip={(
                      <EndedDockStrip
                        sceneCount={2}
                        rollCount={5}
                        onJumpToSummary={() => undefined}
                        actions={(
                          <Button size="sm" onClick={() => undefined}>
                            <Icon name="download" size={14} />
                            <span>导出记录</span>
                          </Button>
                        )}
                      />
                    )}
                  />
                </div>
              </div>
              <FollowLatestCue
                away={dockAway}
                attention={dockMode === "myTurn" || dockMode === "typing" || dockMode === "roll"}
                className="fs-latest-cue--dock"
                onJump={() => { setDockAway(false); }}
              />
            </div>
          </div>
        </MotionCard>

        <MotionCard interactive={false} className="wb-comp-card" style={{ marginTop: "var(--space-4)" }}>
          <h3>富文本 / Markdown 文档编辑器（DocumentEditor）</h3>
          <DocumentEditor
            value={editorText}
            onChange={setEditorText}
            label="模组正文编辑器"
            mentions={[
              { id: "m1", label: "柳残阳", aliases: ["残阳"] },
              { id: "m2", label: "春风亭后院", aliases: ["后院"] },
              { id: "m3", label: "寒江剑谱", aliases: ["剑谱"] },
            ]}
          />
        </MotionCard>
      </section>

      {/* 08b · Document editor kit */}
      <EditorKitSection />

      {/* 09 · Full icon catalog */}
      <section id="icons" className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>全套图标集（{ALL_ICONS.length} 枚）</h2>
          <small>MingCute Core（Apache 2.0）· Fireside 品牌炉火与 3D 骰子</small>
          <Segmented<IconWeight>
            aria-label="图标样式预览"
            value={iconWeight}
            onChange={setIconWeight}
            options={[
              { value: "regular", label: "线框 Regular" },
              { value: "fill", label: "实心 Filled" },
            ]}
          />
        </header>

        <div className="wb-icon-compare-grid">
          <MotionCard interactive={false} ember className="wb-icon-compare-card">
            <div className="wb-row" style={{ justifyContent: "space-between" }}>
              <strong>MingCute · Core Regular</strong>
              <Tag tone="accent">默认</Tag>
            </div>
            <small>导航、按钮和表单使用线框图标。</small>
            <div className="wb-icon-sample-row">
              {ICON_COMPARE_SAMPLES.map(({ key, label }) => (
                <span key={key} title={label}>
                  <Icon name={key} size={22} />
                </span>
              ))}
            </div>
          </MotionCard>

          <MotionCard interactive={false} className="wb-icon-compare-card">
            <div className="wb-row" style={{ justifyContent: "space-between" }}>
              <strong>MingCute · Core Filled</strong>
            </div>
            <small>实心图标用于选中状态和需要强调的提示。</small>
            <div className="wb-icon-sample-row">
              {ICON_COMPARE_SAMPLES.map(({ key, label }) => (
                <span key={key} title={label}>
                  <Icon name={key} size={22} weight="fill" />
                </span>
              ))}
            </div>
          </MotionCard>
        </div>

        <div className="wb-icon-grid">
          {ALL_ICONS.map((name) => (
            <div key={name} className="wb-icon-tile">
              <Icon name={name} size={22} weight={iconWeight} />
              <code>{name}</code>
            </div>
          ))}
        </div>
      </section>

      {/* 10 · Five global theme presets side by side */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>双层主题体系 · 5 套全局色板并排对比</h2>
          <small>微染黑曜石表面 + 主操作色 + 氛围光与细节辅色（ThemeScope 局部生效）</small>
        </header>
        <div className="wb-preset-compare-grid">
          {MODULE_THEME_PRESETS.map((preset) => (
            <ThemeScope key={preset.id} theme={preset} className="wb-preset-stage">
              <MotionCard interactive={false} className="wb-preset-compare-card">
                <div className="wb-row" style={{ justifyContent: "space-between" }}>
                  <span className="fs2-theme-dot-chip">
                    <i aria-hidden="true" />
                    {preset.name}
                  </span>
                  <span className="wb-preset-dots" aria-hidden="true">
                    <i style={{ background: "var(--accent)" }} />
                    <i style={{ background: "var(--fire)" }} />
                    <i style={{ background: "var(--brass)" }} />
                  </span>
                </div>
                <small className="wb-preset-compare-meta">
                  {preset.colors.bgBase} · {preset.colors.accent} · {preset.colors.fire}
                </small>
                <p className="wb-preset-compare-tagline">
                  {preset.tagline}
                </p>
                <span className="wb-preset-mini-bar" aria-hidden="true">
                  {(["bg-base", "bg-panel", "bg-raised", "bg-overlay", "accent", "fire", "brass"] as const).map((tok) => (
                    <i key={tok} style={{ background: `var(--${tok})` }} />
                  ))}
                </span>
                <div className="wb-row wb-preset-compare-actions">
                  <Button size="sm" variant="primary">主要操作</Button>
                  <Button size="sm">次要</Button>
                  <Tag tone="accent">强调</Tag>
                </div>
              </MotionCard>
            </ThemeScope>
          ))}
        </div>
      </section>

      <Dialog
        open={dialogOpen}
        title="保存模组新版本"
        onClose={() => {
          setDialogOpen(false);
        }}
        footer={
          <>
            <Button
              onClick={() => {
                setDialogOpen(false);
              }}
            >
              取消
            </Button>
            <Button
              variant="primary"
              onClick={() => {
                setDialogOpen(false);
              }}
            >
              确认保存 v2.2
            </Button>
          </>
        }
      >
        <p>保存固定版本后，新开的一局将使用这套内容，已经在进行中的旧局不会受到影响。</p>
      </Dialog>

      <Drawer
        open={drawerOpen}
        side="right"
        title="人物文档与私密线索"
        onClose={() => {
          setDrawerOpen(false);
        }}
      >
        <p>抽屉组件用于窄屏牌桌、随身人物文档和 GM 透露面板，带柔和遮罩与流畅滑入动效。</p>
        <Banner tone="info">支持键盘 Esc 关闭与焦点还原。</Banner>
      </Drawer>
      {panelOpen && (
        <FloatingPanel title="我所知" onClose={() => { setPanelOpen(false); }}>
          <div style={{ padding: "var(--space-4)" }}>
            <Field label="角色笔记"><TextArea value={bio} onChange={setBio} rows={4} /></Field>
          </div>
        </FloatingPanel>
      )}
      </div>
      {launchPreview?.phase === "expanding" ? (
        <LaunchTransitionOverlay phase="expanding" origin={launchPreview.origin} />
      ) : null}
      {demoRollStage.open ? (
        <RollStageOverlay
          entry={demoRollStage.active}
          grab={demoRollStage.manual?.preview}
          onCommitGrab={demoRollStage.commitGrab}
          onCancelGrab={demoRollStage.cancelGrab}
          onComplete={demoRollStage.completeActive}
        />
      ) : null}
    </>
  );
}
