// 功能模块登记表的守护（design/20-frontend/11-information-architecture.md §5）：
// 每条路由都归到一个模块；页面标题、导航、设置分区都取自登记表；没有散落在登记表之外的入口或手写的分区链接。
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const src = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => readFileSync(join(src, rel), "utf8");
const {
  APP_MODULES, STORY_MODULES, COMPARE_PAGE, WORLD_TABS, WORLD_EXPORT_PAGE, GLOBAL_SETTINGS_SECTIONS, STORY_SETTINGS_SECTIONS,
  appModuleOf, storyModuleOf,
} = await import("./modules.ts");

/** 不进导航、也不归任何模块的路由，每条写明原因。 */
const UNLISTED_ROUTES = {
  "/theatre/:channelId": "访客与玩家的独立剧场外壳，不在作者导航里",
  "/join/:token": "邀请链接的落地页",
  "*": "找不到页面",
};
/** 剧本内只做重定向的旧路径。 */
const LEGACY_STORY_ROUTES = {
  agents: "旧的角色配置页：重定向到剧本设置的席位与 Agent，或调用记录",
};

function routes() {
  const app = read("app/App.tsx");
  const channelBlock = app.slice(app.indexOf('path: "/channels/:channelId"'), app.indexOf("],", app.indexOf('path: "/channels/:channelId"')));
  const all = [...app.matchAll(/path: "([^"]+)"/g)].map((m) => m[1]);
  const story = [...channelBlock.matchAll(/path: "([^"/][^"]*)"/g)].map((m) => m[1]);
  return { top: all.filter((p) => p.startsWith("/") || p === "*"), story, hasIndex: channelBlock.includes("index: true") };
}

test("App.tsx 的每条顶层路由都归到一个侧栏模块（或登记了不进导航的原因）", () => {
  const owned = new Map();
  for (const [key, m] of Object.entries(APP_MODULES)) for (const r of m.routes) {
    assert(!owned.has(r), `路由 ${r} 同时归属 ${owned.get(r)} 与 ${key}`);
    owned.set(r, key);
  }
  const { top } = routes();
  const orphans = top.filter((p) => !owned.has(p) && !(p in UNLISTED_ROUTES));
  assert.deepEqual(orphans, [], `这些路由没有登记到 shared/modules.ts 的 APP_MODULES.routes：${orphans.join("、")}`);
  const stale = [...owned.keys(), ...Object.keys(UNLISTED_ROUTES)].filter((p) => !top.includes(p));
  assert.deepEqual(stale, [], `登记表里的路由在 App.tsx 里已不存在：${stale.join("、")}`);
});

test("剧本内的每个子页都在剧本顶栏里有位置", () => {
  const { story, hasIndex } = routes();
  assert(hasIndex, "剧本首页（舞台）应是 index 路由");
  const orphans = story.filter((sub) => !storyModuleOf(sub) && !(sub in LEGACY_STORY_ROUTES));
  assert.deepEqual(orphans, [], `这些剧本子页不在 STORY_MODULES 里（顶栏找不到它们）：${orphans.join("、")}`);
  for (const [key, m] of Object.entries(STORY_MODULES)) {
    if (m.to) assert(story.includes(m.to), `STORY_MODULES.${key} 指向的子页 ${m.to} 不存在`);
    for (const sub of m.also ?? []) assert(story.includes(sub), `STORY_MODULES.${key}.also 里的 ${sub} 不存在`);
  }
});

test("面包屑与导航高亮按登记表判断归属", () => {
  assert.equal(appModuleOf("/", null), "home");
  assert.equal(appModuleOf("/", "worlds"), "worlds");
  assert.equal(appModuleOf("/worlds/w1/export", null), "worlds");
  assert.equal(appModuleOf("/channels/c1/settings", null), "stories");
  assert.equal(appModuleOf("/work-versions/v1", null), "works");
  assert.equal(storyModuleOf("compare"), "lines");
  assert.equal(storyModuleOf(""), "stage");
});

test("同一处导航里的名称不重复", () => {
  for (const [name, table] of Object.entries({ APP_MODULES, STORY_MODULES, WORLD_TABS, GLOBAL_SETTINGS_SECTIONS, STORY_SETTINGS_SECTIONS })) {
    const labels = Object.values(table).map((m) => m.label);
    assert.equal(new Set(labels).size, labels.length, `${name} 里有重名：${labels.join("、")}`);
    for (const m of Object.values(table)) assert(m.description.trim(), `${name} 的「${m.label}」缺少一句话说明`);
  }
});

test("页面标题取自登记表，而不是另写一个名字", () => {
  const refs = [
    ...Object.entries(APP_MODULES).map(([key, m]) => [m.page, [`APP_MODULES.${key}.label`, "APP_MODULES["], `APP_MODULES.${key}`]),
    ...Object.entries(STORY_MODULES).map(([key, m]) => [m.page, [`STORY_MODULES.${key}.label`], `STORY_MODULES.${key}`]),
    [COMPARE_PAGE.page, ["COMPARE_PAGE.label"], "COMPARE_PAGE"],
    [WORLD_EXPORT_PAGE.page, ["WORLD_EXPORT_PAGE.label"], "WORLD_EXPORT_PAGE"],
  ].filter(([page]) => page);
  for (const [page, needles, name] of refs) {
    assert(existsSync(join(src, page)), `${name}.page 指向的 ${page} 不存在`);
    const source = read(page);
    assert(needles.some((n) => source.includes(n)), `${page} 的标题没有用登记表里的 ${name}.label`);
  }
});

test("登记的设置分区与世界页分页都实际渲染了，页面里也没有登记表之外的分区", () => {
  const global = read("pages/GlobalSettingsPage.tsx");
  // 设置页用 Record<Section, …> 列出每个分区的内容，缺一个分区 tsc 就报错；这里只确认这种写法还在。
  assert(global.includes("const SECTION_VIEWS: Record<Section,"), "设置页应用 SECTION_VIEWS: Record<Section, …> 渲染分区");
  for (const key of Object.keys(GLOBAL_SETTINGS_SECTIONS)) assert(new RegExp(`\\b${key}: `).test(global.slice(global.indexOf("SECTION_VIEWS"))), `设置页没有渲染分区 ${key}`);
  assert(global.includes("sectionItems(GLOBAL_SETTINGS_SECTIONS)"), "设置页的分区导航应取自 GLOBAL_SETTINGS_SECTIONS");
  const story = read("pages/ChannelSettingsPage.tsx");
  for (const key of Object.keys(STORY_SETTINGS_SECTIONS)) assert(story.includes(`region("${key}")`), `剧本设置没有渲染分区 ${key}`);
  assert(story.includes("sectionItems(STORY_SETTINGS_SECTIONS)"), "剧本设置的分区导航应取自 STORY_SETTINGS_SECTIONS");
  const world = read("pages/WorldPage.tsx");
  for (const key of Object.keys(WORLD_TABS)) assert(world.includes(`tab === "${key}"`), `世界页没有渲染分页 ${key}`);
  assert(world.includes("Object.keys(WORLD_TABS)"), "世界页的分页应取自 WORLD_TABS");
});

test("导航外壳从登记表取名", () => {
  for (const file of ["app/AppShell.tsx", "widgets/ChannelTopBar.tsx", "widgets/AgentOrb.tsx"]) {
    assert(read(file).includes('from "../shared/modules"'), `${file} 应从 shared/modules 取导航名称`);
  }
});

function* sources(dir) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) yield* sources(p);
    else if (/\.(ts|tsx)$/.test(p) && !p.endsWith("shared/modules.ts")) yield p;
  }
}

test("设置分区的深链用 globalSettingsPath / storySettingsPath，不手写 ?section=", () => {
  const hits = [];
  for (const file of sources(src)) {
    const text = readFileSync(file, "utf8");
    if (/["'`][^"'`]*\?section=/.test(text)) hits.push(file.replace(`${src}/`, ""));
  }
  assert.deepEqual(hits, [], `这些文件手写了设置分区链接：${hits.join("、")}`);
});
