import { MOCK_MODULES } from "@fireside/mock/data";
import { MODULE_THEME_PRESETS } from "@fireside/theme";
import {
  Action,
  Banner,
  Button,
  Checkbox,
  Collapsible,
  Combobox,
  Dialog,
  DieCanvas,
  DieIcon,
  Disclosure,
  DocumentEditor,
  Drawer,
  EmptyState,
  ExternalLink,
  Field,
  FilePicker,
  FloatingPanel,
  Icon,
  List,
  Menu,
  MotionCard,
  MultiCheck,
  Narration,
  RadioGroup,
  SearchField,
  SectionNav,
  Segmented,
  Select,
  Speech,
  StageCue,
  StreamingText,
  SurfaceTray,
  Table,
  Tabs,
  Tag,
  TextArea,
  TextInput,
  ThemeScope,
  Toggle,
  type IconName,
  type IconWeight,
} from "@fireside/ui";
import { EditorKitSection } from "./EditorKitSection";
import { glyphNames } from "@fireside/ui/glyphs";
import {
  BookOpen,
  Feather,
  House,
  Palette,
  Send,
  SlidersHorizontal,
  Sparkles,
  Users,
} from "lucide-react";
import { useEffect, useState } from "react";

const STREAM_CHUNKS = [
  "炭盆里的余烬",
  "轻轻爆出",
  "一星火花。",
  "门外的风雪",
  "还没停，",
  "桌上的十面骰",
  "已经稳稳停在",
  "最亮的那一面",
  "——",
  "故事现在",
  "交到你的手里。",
] as const;

const EDITOR_SAMPLE =
  "# 雪夜留灯\n\n**春风亭**的大门被人撞开，哑仆从雪地里跌了进来。\n\n- 雪一直下到`三更`\n- 后院的门闩仍在原处";

const ICON_COMPARE_SAMPLES: readonly {
  readonly key: IconName;
  readonly label: string;
  readonly Lucide: typeof House;
}[] = [
  { key: "home", label: "首页", Lucide: House },
  { key: "book", label: "模组", Lucide: BookOpen },
  { key: "quill", label: "创作", Lucide: Feather },
  { key: "users", label: "在场", Lucide: Users },
  { key: "spark", label: "助手", Lucide: Sparkles },
  { key: "palette", label: "主题", Lucide: Palette },
  { key: "sliders", label: "规范", Lucide: SlidersHorizontal },
  { key: "send", label: "发言", Lucide: Send },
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
  const [dieReplay, setDieReplay] = useState(1);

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
    <div className="wb-spec-stack">
      <div className="wb-section-head">
        <div>
          <h1>组件库</h1>
        </div>
      </div>

      {/* 01 · 按钮、链接与菜单 */}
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

      {/* 02 · 标签、横幅与空状态 */}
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
              icon="book"
              title="还没有收藏的模组"
              actions={
                <>
                  <Button variant="primary" size="sm">逛模组馆</Button>
                  <Button size="sm">创建世界</Button>
                </>
              }
            >
              从内置样例开一局，或者在创作工坊写下你的第一个世界设定。
            </EmptyState>
          </MotionCard>
        </div>
      </section>

      {/* 03 · 导航、分段、标签页与折叠 */}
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

      {/* 04 · 完整表单控件集 */}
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
              <Select
                value={rule}
                onChange={setRule}
                options={[
                  { value: "", label: "无规则" },
                  ...[...new Set(MOCK_MODULES.map(mod => mod.ruleSystem))].map(label => ({ value: label, label })),
                ]}
              />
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
              <Toggle checked={enabled} onChange={setEnabled} label="允许模组主题色接管牌桌" />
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
                      <strong>AI 担任 GM</strong>
                      <small style={{ display: "block" }}>随时开局，自动推进叙述与规则裁定</small>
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

      {/* 05 · 表格与列表 */}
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

      {/* 06 · 卡片层级、黑曜石托盘与实体纸面 */}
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

      {/* 07 · 浮层与抽屉标本（静态可截图 + 实机可点开） */}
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
                <p>保存固定版本后，新开的一局将使用这套内容与主题色配置，正在进行中的旧局不会受到影响。</p>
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

      {/* 08 · Fireside 跑团专属组件（叙事排版 / 3D 骰子 / 文档编辑器） */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>Fireside 跑团专属组件</h2>
          <small>Script · StreamingText · DieCanvas / DieIcon · DocumentEditor</small>
        </header>
        <div className="wb-comp-grid">
          <MotionCard interactive={false} className="wb-comp-card">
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
            <Narration who="GM">雨点打在生锈的雨棚上，远处的灯箱发出断续的电流声。</Narration>
            <Action actor="柳残阳" seat="var(--seat-1)">把半张木板摊在灯下</Action>
            <Speech speaker="柳残阳" seat="var(--seat-1)">
              先把门关上，让他把这幅画画完。
            </Speech>
            <div
              style={{
                minHeight: 82,
                padding: "var(--space-3) var(--space-4)",
                borderRadius: "var(--radius-sm)",
                border: "1px solid var(--line)",
                background: "var(--bg-panel)",
                fontFamily: "var(--font-story)",
                fontSize: 16,
                lineHeight: "28px",
              }}
            >
              <StreamingText key={streamKey} text={streamText} from={0} live={streamFeeding || streamHoldLive} />
            </div>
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
            <div className="wb-dice-trio">
              <div className="wb-dice-cell">
                <DieCanvas sides={6} value={6} rolling replayKey={dieReplay} size={112} inspectable />
                <div className="wb-row" style={{ justifyContent: "center", gap: "var(--space-2)" }}>
                  <DieIcon sides={6} size={16} />
                  <code>D6</code>
                </div>
              </div>
              <div className="wb-dice-cell">
                <DieCanvas sides={10} value={10} rolling replayKey={dieReplay} size={112} inspectable />
                <div className="wb-row" style={{ justifyContent: "center", gap: "var(--space-2)" }}>
                  <DieIcon sides={10} size={16} />
                  <code>D10</code>
                </div>
              </div>
              <div className="wb-dice-cell">
                <DieCanvas sides={20} value={20} rolling replayKey={dieReplay} size={112} inspectable />
                <div className="wb-row" style={{ justifyContent: "center", gap: "var(--space-2)" }}>
                  <DieIcon sides={20} size={16} />
                  <code>D20</code>
                </div>
              </div>
            </div>
            <small style={{ color: "var(--text-3)" }}>
              支持鼠标按住拖拽查看每一面，松手自动复位；同时提供 <code>DieIcon</code> 轻量内联图标。
            </small>
          </MotionCard>
        </div>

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

      {/* 08b · 编辑器组件 */}
      <EditorKitSection />

      {/* 09 · 全套图标集 */}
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

          <MotionCard interactive={false} className="wb-icon-compare-card">
            <div className="wb-row" style={{ justifyContent: "space-between" }}>
              <strong>Lucide · 极简线性（对照组）</strong>
              <Tag>ISC · 1.75px</Tag>
            </div>
            <small>偏 Linear / Vercel 风格的中性工具细线，干脆利落但戏剧温度略低。</small>
            <div className="wb-icon-sample-row">
              {ICON_COMPARE_SAMPLES.map(({ key, label, Lucide }) => (
                <span key={key} title={label}>
                  <Lucide size={20} strokeWidth={1.75} aria-hidden="true" />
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

      {/* 10 · 5 套创作者模组主题色并排对比 */}
      <section className="wb-spec-section">
        <header className="wb-spec-head">
          <h2>双层主题体系 · 5 套模组色板并排对比</h2>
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
        <p>保存固定版本后，新开的一局将使用这套内容与主题色配置，已经在进行中的旧局不会受到影响。</p>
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
  );
}
