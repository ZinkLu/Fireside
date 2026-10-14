// D-063：功能模块按登记表组织——侧栏、剧本侧栏、世界页与设置页的位置和名称一致，界面上不再出现已弃用的说法。
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

interface SampleIds { world_id: string; channel_id: string }
const API = "/api/v1";

async function sample(request: APIRequestContext): Promise<SampleIds> {
  const response = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  expect(response.status()).toBe(201);
  return response.json();
}

/** 06-glossary.md §7.1 的弃用说法（与 glossaryScan.test.mjs 同一来源）。 */
function retiredTerms(): string[] {
  const glossary = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "..", "design", "00-foundation", "06-glossary.md"), "utf8");
  const section = /## 7\.1 [\s\S]*?(?=\n## )/.exec(glossary)?.[0] ?? "";
  return section.split("\n").filter((line) => line.startsWith("| ") && !line.startsWith("| 弃用 ") && !/^\|[-| ]+\|$/.test(line)).map((line) => line.split("|")[1].trim());
}

async function expectNoRetiredWording(page: Page) {
  // 等查询都落定（含后端返回的说明，如运行引擎「能不能跑」），再读页面文字。
  await expect(page.locator("#workspace .query-loading")).toHaveCount(0);
  const text = await page.locator("#workspace").innerText();
  const hits = retiredTerms().filter((term) => /^[\x20-\x7e]+$/.test(term) ? new RegExp(`(?<![A-Za-z])${term}(?![A-Za-z])`).test(text) : text.includes(term));
  expect(hits, `页面上出现了已弃用的说法：${hits.join("、")}`).toEqual([]);
}

async function openSidebar(page: Page) {
  const toggle = page.getByRole("button", { name: "打开导航" });
  if (await toggle.isVisible()) await toggle.click();
}

test("sidebar groups the app modules and names match page titles", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "首页", level: 1 })).toBeVisible();
  await openSidebar(page);
  const create = page.getByRole("navigation", { name: "创作", exact: true });
  await expect(create.getByRole("link")).toHaveText(["首页", "世界", /^剧本/, "作品库"]);
  await expect(page.getByRole("navigation", { name: "工具", exact: true }).getByRole("link")).toHaveText(["创作助手", "导入资料"]);
  await page.locator(".sidebar-bottom").getByRole("link", { name: "设置" }).click();
  await expect(page.getByRole("heading", { name: "设置", level: 1 })).toBeVisible();
});

test("story sidebar lists every story module in two groups, compare stays under 故事线", async ({ page, request }) => {
  const ids = await sample(request);
  await page.goto(`/channels/${ids.channel_id}`);
  await openSidebar(page);
  const nav = page.getByRole("navigation", { name: "剧本导航" });
  await expect(nav.getByRole("group", { name: "创作" }).getByRole("link")).toHaveText(["舞台", "世界与设定", "故事线", "故事诊断"]);
  await expect(nav.getByRole("group", { name: "管理" }).getByRole("link")).toHaveText(["调用记录", "导出与发布", "剧本设置"]);
  await nav.getByRole("link", { name: "故事诊断" }).click();
  await expect(page.getByRole("heading", { name: "故事诊断", level: 1 })).toBeVisible();
  await page.goto(`/channels/${ids.channel_id}/compare`);
  await openSidebar(page);
  await expect(nav.getByRole("link", { name: "故事线" })).toHaveAttribute("aria-current", "page");
  await nav.getByRole("link", { name: "导出与发布" }).click();
  await expect(page.getByRole("heading", { name: "导出与发布", level: 1 })).toBeVisible();
});

test("world page opens on the overview with its stories and world-level actions in the header", async ({ page, request, isMobile }) => {
  const ids = await sample(request);
  await page.goto(`/worlds/${ids.world_id}`);
  await expect(page.getByRole("tab", { name: "概览" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: "使用这个世界的剧本" })).toBeVisible();
  await expect(page.locator(`a[href="/channels/${ids.channel_id}"]`).first()).toBeVisible();
  if (isMobile) {
    const actions = page.getByRole("button", { name: "世界操作", exact: true });
    await expect(actions).toHaveAttribute("aria-expanded", "false");
    await actions.click();
    await expect(actions).toHaveAttribute("aria-expanded", "true");
  }
  for (const name of ["编辑世界", "导入资料", "导出与发布", "新建剧本"]) await expect(page.locator(".world-page-actions").getByText(name, { exact: true })).toBeVisible();
  await page.goto(`/worlds/${ids.world_id}?tab=voices`);
  const selectedTab = page.getByRole("tab", { name: "声线", exact: true });
  await expect(selectedTab).toHaveAttribute("aria-selected", "true");
  await expect(selectedTab).toBeInViewport();
});

test("settings pages use plain configuration wording", async ({ page, request }) => {
  const ids = await sample(request);
  await page.goto("/settings");
  const sections = page.getByRole("navigation", { name: "设置分区" });
  // 分组标题在窄屏上隐藏（导航折成一排按钮），只核对分组与顺序。
  await expect(sections.locator(".settings-nav-group")).toHaveText(["模型与 Agent", "通用"]);
  for (const section of ["services", "models", "catalog", "agents", "appearance", "usage", "data"]) {
    await page.goto(`/settings?section=${section}`);
    await expect(page.locator(".settings-content .panel").first()).toBeVisible();
    if (section === "agents") await expect(page.getByRole("radiogroup", { name: "运行引擎" })).toBeVisible();
    await expectNoRetiredWording(page);
  }
  for (const section of ["basic", "mode", "cast", "rehearsal"]) {
    await page.goto(`/channels/${ids.channel_id}/settings?section=${section}`);
    await expect(page.locator(`#channel-settings-${section} .panel`).first()).toBeVisible();
    await expectNoRetiredWording(page);
  }
});
