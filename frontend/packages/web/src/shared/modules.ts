// glossary-exception: 全局设置分区名含「模型」（06-glossary §7 例外 1）。
// 功能模块登记表（design/20-frontend/11-information-architecture.md）：每个导航入口、页面标题、设置分区的名称只在这里写一次。
// 侧栏、剧本侧栏、世界页分页、两个设置页、Agent 悬浮球与页面 h1 都从这里取名；新增页面或分区先在这里登记，
// modules.test.mjs 校验每条路由都有归属、每个页面用的是登记的名称。
import type { Feature } from "@fireside/domain";
import type { IconName } from "./ui/Icon";

export interface ModuleSpec {
  label: string;
  /** 一句话说明这个模块管什么：设置分区写在导航里，其余用作提示。 */
  description: string;
  /** 用这个名称作标题的页面文件（相对 web/src）；守护测试据此检查页面标题取自登记表。 */
  page?: string;
}

// ---------------------------------------------------------------- 全局：侧栏
export interface AppModule extends ModuleSpec {
  to: string;
  icon: IconName;
  group: "创作" | "工具" | "设置";
  /** 归到这个模块的路由（App.tsx 的 path）；面包屑与导航高亮按它判断。 */
  routes: readonly string[];
}

export const APP_MODULES = {
  home: { label: "首页", description: "继续最近的剧本，浏览世界与剧本", to: "/", icon: "home", group: "创作", routes: ["/"], page: "pages/StudyPage.tsx" },
  worlds: { label: "世界", description: "人物、设定与素材，供多部剧本共用", to: "/?view=worlds", icon: "world", group: "创作", routes: ["/worlds/:worldId", "/worlds/:worldId/export"], page: "pages/StudyPage.tsx" },
  stories: { label: "剧本", description: "在世界里推演的故事", to: "/?view=stories", icon: "book", group: "创作", routes: ["/channels/:channelId"], page: "pages/StudyPage.tsx" },
  works: { label: "作品库", description: "已发布的剧本与模组版本", to: "/works", icon: "archive", group: "创作", routes: ["/works", "/works/:workId", "/work-versions/:versionId"], page: "pages/WorksPage.tsx" },
  assistant: { label: "创作助手", description: "和 AI 一起搭建世界、起草设定", to: "/assistant", icon: "spark", group: "工具", routes: ["/assistant"] },
  import: { label: "导入资料", description: "从小说、模组、规则书或剧本导入到世界", to: "/import", icon: "upload", group: "工具", routes: ["/import"], page: "pages/ImportPage.tsx" },
  settings: { label: "设置", description: "模型服务、Agent、个人偏好与数据", to: "/settings", icon: "settings", group: "设置", routes: ["/settings"], page: "pages/GlobalSettingsPage.tsx" },
} as const satisfies Record<string, AppModule>;
export type AppModuleKey = keyof typeof APP_MODULES;

export const appModulesIn = (group: AppModule["group"]) => (Object.keys(APP_MODULES) as AppModuleKey[]).filter((key) => APP_MODULES[key].group === group);

/** 当前路径属于哪个侧栏模块（面包屑用）；剧本内的页面都归「剧本」。 */
export function appModuleOf(pathname: string, view: string | null): AppModuleKey {
  if (pathname === "/") return view === "worlds" ? "worlds" : view === "stories" ? "stories" : "home";
  if (pathname.startsWith("/channels/")) return "stories";
  if (pathname.startsWith("/worlds/")) return "worlds";
  if (pathname.startsWith("/works") || pathname.startsWith("/work-versions/")) return "works";
  if (pathname === "/assistant") return "assistant";
  if (pathname === "/import") return "import";
  if (pathname === "/settings") return "settings";
  return "home";
}

// ---------------------------------------------------------------- 剧本内：侧栏
export interface StoryModule extends ModuleSpec {
  /** 相对 /channels/:channelId 的子路径；空串是舞台。 */
  to: string;
  group: "创作" | "管理";
  /** 角色视图下按能力表隐藏。 */
  feature?: Feature;
  /** 同属这个模块、但不单独进导航的子页（如对比属于故事线）。 */
  also?: readonly string[];
}

export const STORY_MODULES = {
  stage: { label: "舞台", description: "开幕、推演、定稿", to: "", group: "创作", page: "pages/StagePage.tsx" },
  world: { label: "世界与设定", description: "人物、设定、事件与关系，按当前故事线查看", to: "world", group: "创作", page: "pages/ChannelWorldPage.tsx" },
  lines: { label: "故事线", description: "幕与分岔、正传与番外、对比两条线", to: "lines", group: "创作", feature: "lines", also: ["compare"], page: "pages/LinesPage.tsx" },
  insights: { label: "故事诊断", description: "伏笔、闲置设定、冲突与桌外反馈", to: "insights", group: "创作", feature: "insights", page: "pages/InsightsPage.tsx" },
  traces: { label: "调用记录", description: "每次 Agent 调用的上下文、思考与工具调用", to: "traces", group: "管理", feature: "agents", page: "pages/TracesPage.tsx" },
  export: { label: "导出与发布", description: "导出文件，或发布固定版本到作品库", to: "export", group: "管理", feature: "export", page: "pages/ExportPage.tsx" },
  settings: { label: "剧本设置", description: "名称、模式、席位与 Agent、推演、外观", to: "settings", group: "管理", feature: "channelSettings", page: "pages/ChannelSettingsPage.tsx" },
} as const satisfies Record<string, StoryModule>;
export type StoryModuleKey = keyof typeof STORY_MODULES;

export const STORY_MODULE_KEYS = Object.keys(STORY_MODULES) as StoryModuleKey[];
/** 按通用形状读取（feature / also 只在部分条目上）。 */
export const storyModule = (key: StoryModuleKey): StoryModule => STORY_MODULES[key];
/** 当前子路径属于哪个剧本模块：对比页算在故事线下。 */
export const storyModuleOf = (sub: string): StoryModuleKey | undefined => STORY_MODULE_KEYS.find((key) => storyModule(key).to === sub || Boolean(storyModule(key).also?.includes(sub)));

/** 剧本内子页的完整路径。 */
export const storyPath = (channelId: string, key: StoryModuleKey, search = "") => `/channels/${channelId}${STORY_MODULES[key].to ? `/${STORY_MODULES[key].to}` : ""}${search}`;

/** 对比是故事线的子页，标题单独登记。 */
export const COMPARE_PAGE = { label: "对比故事线", description: "两条故事线的逐幕差异、设定差异与人物状态", page: "pages/ComparePage.tsx" } as const satisfies ModuleSpec;
export const comparePath = (channelId: string, a: string, b: string) => `/channels/${channelId}/compare?${new URLSearchParams({ a, b }).toString()}`;

// ---------------------------------------------------------------- 世界页：分页
export const WORLD_TABS = {
  overview: { label: "概览", description: "简介、规模，以及用这个世界的剧本" },
  entities: { label: "人物与事物", description: "人物、地点、物件、势力与概念" },
  facts: { label: "设定", description: "所有剧本共用的世界设定" },
  graph: { label: "关系图谱", description: "人物与事物之间的关系" },
  media: { label: "素材与画风", description: "图片、声音素材与生成用的画风" },
  voices: { label: "声线", description: "旁白与人物配音用的声音" },
  build: { label: "AI 起草", description: "让 AI 起草设定，审阅后采纳" },
} as const satisfies Record<string, ModuleSpec>;
export type WorldTabKey = keyof typeof WORLD_TABS;

/** 世界级的导出与发布（世界页抬头的操作，独立成页）。 */
export const WORLD_EXPORT_PAGE = { label: "导出与发布", description: "导出世界模组文件，或把模组发布为固定版本到作品库", page: "pages/ExportPage.tsx" } as const satisfies ModuleSpec;

// ---------------------------------------------------------------- 设置分区
export interface SettingsSection extends ModuleSpec {
  group?: string;
}

export const GLOBAL_SETTINGS_SECTIONS = {
  services: { label: "模型服务", description: "服务地址与 API 密钥", group: "模型与 Agent" },
  models: { label: "模型分配", description: "各类任务默认用哪个模型", group: "模型与 Agent" },
  catalog: { label: "模型目录", description: "文本模型的价格、上下文与能力", group: "模型与 Agent" },
  agents: { label: "Agent", description: "运行引擎与 Agent 模板", group: "模型与 Agent" },
  appearance: { label: "个人偏好", description: "名称、头像、显示与货币", group: "通用" },
  usage: { label: "用量与花费", description: "调用次数与费用", group: "通用" },
  data: { label: "数据与维护", description: "检查与清理", group: "通用" },
} as const satisfies Record<string, SettingsSection>;
export type GlobalSettingsKey = keyof typeof GLOBAL_SETTINGS_SECTIONS;

export const STORY_SETTINGS_SECTIONS = {
  basic: { label: "基本", description: "名称与归档" },
  mode: { label: "模式", description: "编剧或跑团，启用哪些功能" },
  cast: { label: "席位与 Agent", description: "谁来扮演，Agent 怎么演" },
  rehearsal: { label: "推演", description: "轮数、并行、花费与提醒" },
  appearance: { label: "外观", description: "故事主题" },
} as const satisfies Record<string, SettingsSection>;
export type StorySettingsKey = keyof typeof STORY_SETTINGS_SECTIONS;

/** 设置导航项：按登记顺序展开成 SectionNav 需要的数组。 */
export const sectionItems = <K extends string>(sections: Record<K, SettingsSection>) =>
  (Object.keys(sections) as K[]).map((key) => ({ key, label: sections[key].label, description: sections[key].description, group: sections[key].group }));

/** 设置深链：其他页面跳到某个设置分区时用，免得手写分区名。 */
export const globalSettingsPath = (key: GlobalSettingsKey) => `/settings?section=${key}`;
export const storySettingsPath = (channelId: string, key: StorySettingsKey, extra = "") => `/channels/${channelId}/settings${key === "basic" ? (extra ? `?${extra}` : "") : `?section=${key}${extra ? `&${extra}` : ""}`}`;
