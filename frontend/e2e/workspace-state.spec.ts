import { expect, test, type Page } from "@playwright/test";
import type { JsonObject } from "@fireside/domain";
import { API, sampleVersion, watchErrors } from "./helpers";

interface WorldRef {
  id: string;
}

interface WorldSummary {
  id: string;
  name: string;
  rules: string;
}

interface RuleRef {
  system: string;
  world_id: string;
}

interface EntityRef {
  id: string;
}

interface LobbyRef {
  version: { module_id: string };
}

interface MarkdownImport {
  created: string[];
}

/** Playwright reports text frames as string and binary frames as Buffer. */
function isTextFrame(payload: string | Buffer): payload is string {
  return typeof payload === "string";
}

function selection(page: Page) {
  return page.evaluate(() => {
    const range = window.getSelection();

    return { paragraph: range?.anchorNode?.textContent, anchor: range?.anchorOffset, head: range?.focusOffset };
  });
}

test("Large workspaces load only opened files and restore their selection, scroll and tree path", async ({ page, request }) => {
  const name = `Atlas ${Date.now().toString(36)}`;
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name } })).json();
  const path = `/worlds/${world.id}`;
  const paragraphs = Array.from({ length: 90 }, (_, i) => `Paragraph ${i} in the hidden archive.`);

  const imported = await request.post(`${API}${path}/entries/markdown`, { data: { files: [
    ...Array.from({ length: 125 }, (_, i) => ({ filename: `Map ${i}.md`, text: `Unopened body ${i}` })),
    { filename: "Archives/Harbor/Logbook.md", text: paragraphs.join("\n\n") },
  ] } });

  expect(imported.ok()).toBe(true);
  const { created }: MarkdownImport = await imported.json();
  const logbook = created.at(-1)!;
  const details: string[] = [], opened: string[] = [], bulk: string[] = [];
  page.on("request", req => {
    const pathname = new URL(req.url()).pathname;

    if (pathname === API + path + "/entities") bulk.push(pathname);
    const id = pathname.match(/\/entities\/([^/]+)$/)?.[1];

    if (id) details.push(id);
  });
  // Document bodies join their collaboration room over the shared realtime socket.
  page.on("websocket", ws => {
    ws.on("framesent", frame => {
      if (!isTextFrame(frame.payload)) return;
      const message: { type?: string; entity_id?: string } = JSON.parse(frame.payload);

      if (message.type === "doc.subscribe" && message.entity_id) opened.push(message.entity_id);
    });
  });

  const directory = page.waitForResponse(res => res.url().endsWith(path + "/document-directory"));
  await page.goto(path);
  const rows: JsonObject[] = await (await directory).json();
  expect(rows).toHaveLength(created.length);
  expect(rows.every(row => Object.keys(row).sort().join() === "aliases,avatar_ref,doc_type,id,meta,name,source")).toBe(true);
  await expect(page.getByRole("region", { name: "工作区扉页" })).toBeVisible();
  await expect(page.getByRole("heading", { name })).toBeVisible();
  expect(await page.getByRole("treeitem").count()).toBeLessThan(70);
  expect(details).toEqual([]);
  expect(opened).toEqual([]);

  await page.keyboard.press("Control+k");
  const palette = page.getByRole("combobox", { name: "搜索文件和正文" });
  const many = page.waitForResponse(res => new URL(res.url()).pathname.endsWith("/document-search"));
  await palette.fill("unopened body");
  expect(await (await many).json()).toHaveLength(125);
  const results = page.getByRole("listbox", { name: "搜索文件和正文" });
  await expect(results.getByRole("option")).toHaveCount(100);
  await results.evaluate(el => { el.scrollTop = el.scrollHeight; });
  await expect(results.getByRole("option")).toHaveCount(125);
  await palette.fill("hidden archive");
  const hit = page.getByRole("option", { name: /Logbook/ });
  await expect(hit).toBeVisible();
  expect(details).toEqual([]);
  expect(opened).toEqual([]);
  await hit.click();
  const main = page.getByRole("main", { name: "文档" });
  const body = main.getByRole("textbox", { name: "正文", exact: true });
  const active = page.getByRole("treeitem", { name: "Logbook" });
  await expect(active).toBeInViewport();
  await expect(active).toHaveAttribute("aria-selected", "true");
  const line = body.locator("p").nth(47);
  await line.click();
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Shift+ArrowRight");
  const saved = await selection(page);
  expect(saved).toEqual({ paragraph: paragraphs[47], anchor: 1, head: 2 });
  const scroll = await main.evaluate(el => (el.scrollTop += 120));
  expect(scroll).toBeGreaterThan(500);

  for (const revisit of ["refresh", "catalog"]) {
    if (revisit === "refresh") await page.reload();
    else {
      await page.getByRole("link", { name: "返回世界" }).click();
      await page.getByRole("link").filter({ has: page.getByRole("heading", { name, exact: true }) }).click();
    }

    await expect(page).toHaveURL(new RegExp(`doc=${logbook}$`));
    await expect(body.locator("p")).toHaveCount(paragraphs.length);
    await expect(body).toBeFocused();
    await expect.poll(() => selection(page)).toEqual(saved);
    await expect.poll(async () => Math.abs(await main.evaluate(el => el.scrollTop) - scroll)).toBeLessThanOrEqual(1);
    await expect(active).toHaveAttribute("aria-selected", "true");
    await expect(active).toBeInViewport();

    for (const folder of ["Archives", "Harbor"]) await expect(page.getByRole("treeitem", { name: folder })).toHaveAttribute("aria-expanded", "true");
  }

  // Continue from a collapsed caret after reloading without clicking the editor again.
  await page.keyboard.press("ArrowLeft");
  const caret = { ...saved, head: saved.anchor };
  await expect.poll(() => selection(page)).toEqual(caret);
  await page.reload();
  await expect(body).toBeFocused();
  await expect.poll(() => selection(page)).toEqual(caret);
  await page.keyboard.type("X");
  await expect(line).toHaveText("PXaragraph 47 in the hidden archive.");
  expect(new Set(details)).toEqual(new Set([logbook]));
  expect(new Set(opened)).toEqual(new Set([logbook]));

  // An explicit link wins over the remembered file. A deleted bookmark never opens another body.
  const first = created[0];
  await page.goto(`${path}?doc=${first}`);
  await expect(body).toHaveText("Unopened body 0");
  expect((await request.delete(`${API}/entities/${first}`)).ok()).toBe(true);
  details.length = 0;
  opened.length = 0;
  await page.goto(path);
  await expect(page.getByRole("region", { name: "工作区扉页" })).toBeVisible();
  expect(details).toEqual([]);
  expect(opened).toEqual([]);
  expect(bulk).toEqual([]);
});

test("Switching files during a slow open keeps the latest document selected", async ({ page, request }) => {
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name: "Two maps" } })).json();
  const path = `/worlds/${world.id}`;

  const imported = await request.post(`${API}${path}/entries/markdown`, { data: { files: [
    { filename: "North.md", text: "Northern coast" }, { filename: "South.md", text: "Southern reef" },
  ] } });

  const { created: [north, south] }: MarkdownImport = await imported.json();
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/entities/${north}`, async route => { await hold; await route.continue(); });
  await page.goto(path);
  const loading = page.waitForRequest(req => req.url().endsWith(`/entities/${north}`));
  await page.getByRole("treeitem", { name: "North" }).click();
  await loading;
  const body = page.getByRole("textbox", { name: "正文", exact: true });

  try {
    await page.getByRole("treeitem", { name: "South" }).click();
    await expect(body).toHaveText("Southern reef");
  } finally { release(); }

  await page.goto(path);
  await expect(body).toHaveText("Southern reef");
  await expect(page).toHaveURL(new RegExp(`doc=${south}$`));
  await expect(page.getByRole("treeitem", { name: "South" })).toHaveAttribute("aria-selected", "true");
});

test("Workspace cover renders accurate stats without bulk reads, rule selection chain covers first/revisit/direct-link, and module version sits beside Play", async ({ page, request }, testInfo) => {
  const errors = watchErrors(page);
  const stamp = Date.now().toString(36);
  const versionId = await sampleVersion(request);

  // 1. 1,163-entry SRD world cover: exact stats, search/create/start/continue actions, zero bulk or entity detail fetches.
  const worlds: WorldSummary[] = await (await request.get(`${API}/worlds`)).json();
  const srd = worlds.find((w) => w.rules === "dnd5e_srd")!;
  const bulkReads: string[] = [];
  const entityReads: string[] = [];

  page.on("request", (req) => {
    const pathname = new URL(req.url()).pathname;

    if (req.method() === "GET" && pathname === `${API}/worlds/${srd.id}/entities`) bulkReads.push(pathname);

    if (req.method() === "GET" && /^\/api\/v1\/entities\/[^/]+$/.test(pathname)) entityReads.push(pathname);
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/worlds/${srd.id}`);
  const cover = page.getByRole("region", { name: "工作区扉页" });
  await expect(cover).toBeVisible();
  await expect(cover.getByRole("heading", { name: srd.name })).toBeVisible();
  await expect(cover.getByLabel("工作区统计")).toContainText("1,163");
  await expect(cover.getByRole("button", { name: "从这里开始" })).toBeVisible();
  await expect(cover.getByRole("button", { name: "搜索文档" })).toBeVisible();
  await expect(cover.getByRole("button", { name: "新建文档" })).toBeVisible();
  expect(bulkReads).toEqual([]);
  expect(entityReads).toEqual([]);
  await page.screenshot({ path: testInfo.outputPath("srd-world-cover-1440.png") });

  // Cover search button opens QuickOpen palette.
  await cover.getByRole("button", { name: "搜索文档" }).click();
  await expect(page.getByRole("combobox", { name: "搜索文件和正文" })).toBeVisible();
  await page.keyboard.press("Escape");

  // Open a doc via "从这里开始", then return to cover via menu -> "继续上次" resumes that doc.
  await cover.getByRole("button", { name: "从这里开始" }).click();
  const titleInput = page.getByRole("textbox", { name: "标题" });
  await expect(titleInput).toBeVisible();
  const openedTitle = await titleInput.inputValue();
  await page.getByRole("button", { name: "世界操作" }).click();
  await page.getByRole("menuitem", { name: "工作区扉页" }).click();
  await expect(cover).toBeVisible();
  await expect(cover.getByRole("button", { name: "继续上次" })).toBeVisible();
  await cover.getByRole("button", { name: "继续上次" }).click();
  await expect(titleInput).toHaveValue(openedTitle);
  expect(bulkReads).toEqual([]);

  // 2. Module workspace places version pill beside the Play button.
  const lobby: LobbyRef = await (await request.get(`${API}/module-versions/${versionId}/lobby`)).json();
  await page.goto(`/modules/${lobby.version.module_id}`);
  const playCluster = page.getByTestId("editor-play-cluster");
  await expect(playCluster).toBeVisible();
  await expect(playCluster.getByTestId("editor-version-pill")).toHaveText(/^v\d+$/);
  await expect(playCluster.getByRole("link", { name: "试玩" })).toBeVisible();
  const versionBox = (await playCluster.getByTestId("editor-version-pill").boundingBox())!;
  const playBox = (await playCluster.getByRole("link", { name: "试玩" }).boundingBox())!;
  expect(Math.abs(versionBox.y - playBox.y)).toBeLessThanOrEqual(4);
  expect(playBox.x - (versionBox.x + versionBox.width)).toBeLessThanOrEqual(16);

  // 3. Rule initial open selection chain: first visit -> revisit (last read) -> direct link -> cover "从这里开始" -> empty cover.
  const ruleSystem = `chain_${stamp}`;
  const ruleRes = await request.put(`${API}/rules/${ruleSystem}`, { data: { title: `规则链 ${stamp}`, doc_types: [{ key: "event", label: "事件" }] } });
  expect(ruleRes.ok()).toBe(true);
  const rule: RuleRef = await ruleRes.json();
  const alpha: EntityRef = await (await request.post(`${API}/worlds/${rule.world_id}/entities`, { data: { name: "总纲初章", doc_type: "text" } })).json();
  const beta: EntityRef = await (await request.post(`${API}/worlds/${rule.world_id}/entities`, { data: { name: "进阶细则", doc_type: "text" } })).json();

  // First visit: opens first readable document ("总纲初章").
  await page.goto(`/rules/${ruleSystem}`);
  await expect(titleInput).toHaveValue("总纲初章");
  await expect(page).toHaveURL(new RegExp(`doc=${alpha.id}$`));

  // Switch to second document, leave, and revisit -> opens last-read document ("进阶细则").
  await page.getByRole("tree", { name: "规则文件" }).getByRole("treeitem", { name: "进阶细则" }).click();
  await expect(titleInput).toHaveValue("进阶细则");
  await page.goto("/rules");
  await page.goto(`/rules/${ruleSystem}`);
  await expect(titleInput).toHaveValue("进阶细则");
  await expect(page).toHaveURL(new RegExp(`doc=${beta.id}$`));

  // Direct link overrides last-read document.
  await page.goto(`/rules/${ruleSystem}?doc=${alpha.id}`);
  await expect(titleInput).toHaveValue("总纲初章");

  // Rule cover: accurate count (2), "从这里开始" points to selection chain result ("总纲初章").
  await page.getByRole("button", { name: "规则操作" }).click();
  await page.getByRole("menuitem", { name: "工作区扉页" }).click();
  await expect(cover).toBeVisible();
  await expect(cover.getByLabel("工作区统计")).toContainText("2");
  await expect(cover).toContainText("《总纲初章》");

  // Responsive 1440 / 1100 / 390 + prefers-reduced-motion on cover without horizontal overflow.
  await page.emulateMedia({ reducedMotion: "reduce" });

  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 1100, height: 800 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await expect(cover).toBeVisible();
    await expect(cover.getByTestId("editor-cover-card")).toHaveCSS("animation-duration", "0s");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, `Rule cover at ${String(viewport.width)}px overflowed horizontally`).toBeLessThanOrEqual(1);
  }

  await page.screenshot({ path: testInfo.outputPath("rule-cover-390.png") });
  await cover.getByRole("button", { name: "从这里开始" }).click();
  await expect(titleInput).toHaveValue("总纲初章");

  // Empty rule directory renders the cover with empty prompt.
  const emptySystem = `empty_${stamp}`;
  expect((await request.put(`${API}/rules/${emptySystem}`, { data: { title: `空规则 ${stamp}`, doc_types: [] } })).ok()).toBe(true);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/rules/${emptySystem}`);
  await expect(cover).toBeVisible();
  await expect(cover.getByRole("heading", { name: `空规则 ${stamp}` })).toBeVisible();
  await expect(cover.getByRole("heading", { name: "第一页还空着。" })).toBeVisible();
  expect(errors).toEqual([]);
});
