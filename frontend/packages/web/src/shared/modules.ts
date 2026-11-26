// glossary-exception: Global settings section labels include model terminology.
// Central registry for navigation labels, page titles and settings sections.
// Register new modules here before using them in navigation or a page heading.
// Registry tests verify both route ownership and heading sources.
import type { IconName } from "./ui/Icon";

export interface ModuleSpec {
  label: string;
  /** A short description for the settings navigation or tooltip. */
  description: string;
  /** Page path relative to web/src. Registry tests use it to verify page titles. */
  page?: string;
}

// Main navigation
export interface AppModule extends ModuleSpec {
  to: string;
  icon: IconName;
  navigation?: boolean;
  /** Routes owned by this module, used for breadcrumbs and navigation highlighting. */
  routes: readonly string[];
}

export const APP_MODULES = {
  home: { label: "大厅", description: "继续进行中的对局，挑选冒险开新局", to: "/", icon: "dices", routes: ["/", "/play/new/:versionId"], page: "pages/HomePage.tsx" },
  games: { label: "最近对局", description: "查看进行中与已结束的对局", to: "/games", icon: "clock", routes: ["/games"], page: "pages/RecentGamesPage.tsx" },
  worlds: { label: "世界", description: "人物、地点、物件与事件，写成一份可翻阅的资料", to: "/worlds", icon: "world", routes: ["/worlds", "/worlds/:worldId"], page: "pages/WorldsPage.tsx" },
  modules: { label: "模组", description: "整理文档、安排入座人物，保存版本后开局", to: "/modules", icon: "module", routes: ["/modules", "/modules/:moduleId"], page: "pages/ModulesPage.tsx" },
  rules: { label: "规则", description: "新建或导入规则资料：规则正文、文档类型与检定沙盒", to: "/rules", icon: "dice", routes: ["/rules", "/rules/:system"], page: "pages/RulesPage.tsx" },
  assistant: { label: "创作助手", description: "和 AI 一起搭建世界、起草设定", to: "/worlds", icon: "quill", navigation: false, routes: [] },
  settings: { label: "设置", description: "模型服务、智能体、个人偏好与数据", to: "/settings", icon: "settings", routes: ["/settings"], page: "pages/settings/GlobalSettingsPage.tsx" },
} as const satisfies Record<string, AppModule>;

export type AppModuleKey = keyof typeof APP_MODULES;

export const DOCUMENT_WORKSPACE_ROUTE_ID = "document-workspace";
export const WIDE_WINDOW_HANDLE = "requires-wide-window";
export const VIEWPORT_FIT_HANDLE = "viewport-fit";

/** Resolve the selected module for the current pathname. */
export function appModuleOf(pathname: string): AppModuleKey {
  if (pathname === "/games" || pathname.startsWith("/games/")) return "games";

  if (pathname === "/worlds" || pathname.startsWith("/worlds/")) return "worlds";

  if (pathname === "/modules" || pathname.startsWith("/modules/")) return "modules";

  if (pathname === "/rules" || pathname.startsWith("/rules/")) return "rules";

  if (pathname === "/settings") return "settings";

  return "home";
}

// World and module deep links
export function worldEditorPath(worldId: string, search = "") {
  return search ? `/worlds/${worldId}?${search}` : `/worlds/${worldId}`;
}

export function modulePath(moduleId: string, search = "") {
  return search ? `/modules/${moduleId}?${search}` : `/modules/${moduleId}`;
}

export function rulePath(system: string) {
  return `/rules/${encodeURIComponent(system)}`;
}

// Settings sections
export interface SettingsSection extends ModuleSpec {
  group?: string;
}

export const GLOBAL_SETTINGS_SECTIONS = {
  services: { label: "模型服务", description: "服务地址与 API 密钥", group: "模型与智能体" },
  models: { label: "模型分配", description: "各类任务默认用哪个模型", group: "模型与智能体" },
  catalog: { label: "模型目录", description: "文本模型的价格、上下文与能力", group: "模型与智能体" },
  agents: { label: "Agent", description: "运行引擎与模板配置", group: "模型与智能体" },
  appearance: { label: "个人偏好", description: "名称、头像、字体与货币", group: "通用" },
  usage: { label: "用量与花费", description: "调用次数、趋势与费用", group: "通用" },
  security: { label: "安全", description: "房主访问口令", group: "通用" },
  data: { label: "数据与维护", description: "检查与清理", group: "通用" },
} as const satisfies Record<string, SettingsSection>;

export type GlobalSettingsKey = keyof typeof GLOBAL_SETTINGS_SECTIONS;

/** Build settings navigation in registry order. */
// SAFETY: Object.keys enumerates exactly the declared K keys of the exhaustive `sections` record.
export const sectionItems = <K extends string>(sections: Record<K, SettingsSection>) =>
  (Object.keys(sections) as K[]).map((key) => ({ key, label: sections[key].label, description: sections[key].description, group: sections[key].group }));

/** Use this helper for links to a particular settings section. */
export const globalSettingsPath = (key: GlobalSettingsKey) => `/settings?section=${key}`;
