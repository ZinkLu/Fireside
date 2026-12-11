// Central registry for navigation labels and page titles.
// Register new modules here before using them in navigation or a page heading.
// Registry tests verify both route ownership and heading sources.
import type { IconName } from "@fireside/ui";

export type AppModuleIconName = IconName | "d20";

export interface ModuleSpec {
  label: string;
  /** A short description for navigation tooltips. */
  description: string;
  /** Page path relative to web/src. Registry tests use it to verify page titles. */
  page?: string;
}

// Main navigation
export interface AppModule extends ModuleSpec {
  to: string;
  icon: AppModuleIconName;
  navigation?: boolean;
  /** Routes owned by this module, used for breadcrumbs and navigation highlighting. */
  routes: readonly string[];
}

export const APP_MODULES = {
  home: { label: "大厅", description: "继续进行中的对局，挑选冒险开新局", to: "/", icon: "d20", routes: ["/", "/play/new/:versionId"], page: "pages/home/HomePage.tsx" },
  worlds: { label: "世界", description: "人物、地点、物件与事件，写成一份可翻阅的资料", to: "/worlds", icon: "map", routes: ["/worlds", "/worlds/:worldId"], page: "pages/worlds/WorldsPage.tsx" },
  modules: { label: "模组", description: "整理文档、安排入座人物，保存版本后开局", to: "/modules", icon: "scroll", routes: ["/modules", "/modules/:moduleId"], page: "pages/modules/ModulesPage.tsx" },
  rules: { label: "规则", description: "新建或导入规则资料：规则正文、文档类型与检定沙盒", to: "/rules", icon: "rulebook", routes: ["/rules", "/rules/:system"], page: "pages/rules/RulesPage.tsx" },
  assistant: { label: "创作助手", description: "和 AI 一起搭建世界、起草设定", to: "/worlds", icon: "quill", navigation: false, routes: [] },
} as const satisfies Record<string, AppModule>;

export type AppModuleKey = keyof typeof APP_MODULES;

export const DOCUMENT_WORKSPACE_ROUTE_ID = "document-workspace";
export const WIDE_WINDOW_HANDLE = "requires-wide-window";
export const VIEWPORT_FIT_HANDLE = "viewport-fit";

/** Resolve the selected module for the current pathname. */
export function appModuleOf(pathname: string): AppModuleKey {
  if (pathname === "/worlds" || pathname.startsWith("/worlds/")) return "worlds";

  if (pathname === "/modules" || pathname.startsWith("/modules/")) return "modules";

  if (pathname === "/rules" || pathname.startsWith("/rules/")) return "rules";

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
