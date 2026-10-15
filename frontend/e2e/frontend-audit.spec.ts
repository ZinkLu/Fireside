import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import type { Entity } from "@fireside/api-client";

// Regressions for design/20-frontend/13-frontend-audit.md (FE-A01 … FE-A05).
const API = "/api/v1";

async function wikiWorld(request: APIRequestContext, name: string) {
  const world = await (await request.post(`${API}/worlds`, { data: { name } })).json() as { id: string };
  const person = await (await request.post(`${API}/worlds/${world.id}/entities`, { data: {
    kind: "character", name: "林舟", summary: "常在码头值夜。", profile: { persona: "耐心而谨慎", initial_beliefs: ["海雾会退去"] },
  } })).json() as Entity;
  const place = await (await request.post(`${API}/worlds/${world.id}/entities`, { data: { kind: "place", name: "北港", summary: "雾中的港口。" } })).json() as Entity;
  return { world, person, place };
}

/** Pick an entry the way the layout offers it: the index on wide screens, the entry selector on phones. */
async function openEntry(page: Page, isMobile: boolean, entry: Entity) {
  if (isMobile) {
    await page.getByRole("combobox", { name: "当前档案", exact: true }).click();
    await page.getByRole("option", { name: new RegExp(`^${entry.name}`) }).click();
  } else {
    await page.getByRole("navigation", { name: "档案索引" }).getByRole("button", { name: new RegExp(`^${entry.name}`) }).click();
  }
  await expect(page).toHaveURL(new RegExp(`entity=${entry.id}`));
}

test("FE-A01 an unsaved Wiki draft survives switching entries, filters, tabs and a refresh", async ({ page, request, isMobile }, testInfo) => {
  const { world, person, place } = await wikiWorld(request, "草稿回归世界");
  const writes: string[] = [];
  page.on("request", (r) => { if (r.method() === "PATCH" && r.url().includes("/entities/")) writes.push(r.url()); });
  await page.goto(`/worlds/${world.id}?tab=entities&entity=${person.id}`);
  const article = page.locator(".entity-wiki-article");
  await article.getByRole("button", { name: "编辑档案", exact: true }).click();
  const summary = article.getByRole("textbox", { name: "简介", exact: true });
  await summary.fill("草稿：守夜人记下了每一艘船。");
  const restored = async () => {
    await expect(summary).toHaveValue("草稿：守夜人记下了每一艘船。");
    await expect(article.getByRole("status").filter({ hasText: "已恢复上次未保存的修改" })).toBeVisible();
  };

  // Index or entry selector: the other entry opens read-only, the draft's entry is marked unsaved.
  await openEntry(page, isMobile, place);
  await expect(article.getByRole("heading", { name: "北港", exact: true })).toBeVisible();
  if (isMobile) {
    await page.getByRole("combobox", { name: "当前档案", exact: true }).click();
    await expect(page.getByRole("option", { name: "林舟（未保存）", exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
  } else {
    await expect(page.getByRole("navigation", { name: "档案索引" }).getByRole("button", { name: /^林舟/ })).toContainText("未保存");
    await page.screenshot({ path: testInfo.outputPath("draft-marked.png") });
  }
  await openEntry(page, isMobile, person);
  await restored();
  await page.screenshot({ path: testInfo.outputPath("draft-restored.png") });

  // A search that hides the entry, then clearing it.
  const search = page.getByRole("searchbox", { name: "搜索人物与事物", exact: true });
  await search.fill("雾中");
  await expect(article.getByRole("heading", { name: "北港", exact: true })).toBeVisible();
  await search.fill("");
  await restored();

  // A type filter that hides the entry, then all types again.
  if (isMobile) {
    const kinds = page.getByRole("combobox", { name: "档案类型", exact: true });
    await kinds.click();
    await page.getByRole("option", { name: /^地点/ }).click();
    await expect(article.getByRole("heading", { name: "北港", exact: true })).toBeVisible();
    await kinds.click();
    await page.getByRole("option", { name: /^全部类型/ }).click();
  } else {
    const kinds = page.getByRole("group", { name: "按档案类型筛选" });
    await kinds.getByRole("button", { name: /^地点/ }).click();
    await expect(article.getByRole("heading", { name: "北港", exact: true })).toBeVisible();
    await kinds.getByRole("button", { name: /^全部/ }).click();
  }
  await restored();

  // Leaving the tab unmounts the panel.
  await page.getByRole("tab", { name: "概览", exact: true }).click();
  await expect(article).toHaveCount(0);
  await page.getByRole("tab", { name: "人物与事物", exact: true }).click();
  await restored();

  // A refresh keeps the draft; closing the tab is the one departure that would lose it, so the browser asks first.
  const dialog = new Promise<string>((resolve) => { page.once("dialog", (d) => { resolve(d.type()); void d.accept(); }); });
  await page.reload();
  expect(await dialog).toBe("beforeunload");
  await restored();

  // Only an explicit discard drops it.
  await article.getByRole("button", { name: "取消编辑", exact: true }).click();
  await expect(article.getByText("常在码头值夜。", { exact: true })).toBeVisible();
  await openEntry(page, isMobile, place);
  await openEntry(page, isMobile, person);
  await expect(article.getByRole("button", { name: "编辑档案", exact: true })).toBeVisible();
  await expect(article.getByRole("textbox")).toHaveCount(0);
  expect(writes).toEqual([]);
});

test("FE-A01 a failed save keeps the input, and an outdated draft never replaces a newer entry", async ({ page, request, isMobile }) => {
  const { world, person, place } = await wikiWorld(request, "草稿冲突世界");
  await page.goto(`/worlds/${world.id}?tab=entities&entity=${person.id}`);
  const article = page.locator(".entity-wiki-article");
  await article.getByRole("button", { name: "编辑档案", exact: true }).click();
  const summary = article.getByRole("textbox", { name: "简介", exact: true });
  await summary.fill("这一版先保存失败。");
  const entryRoute = `**${API}/entities/${person.id}`;
  await page.route(entryRoute, (route) => route.request().method() === "PATCH" ? route.fulfill({ status: 500, json: { code: "E_INTERNAL" } }) : route.continue());
  const save = article.getByRole("button", { name: "保存档案", exact: true });
  await save.click();
  await expect(article.getByRole("alert")).toBeVisible();
  await expect(summary).toHaveValue("这一版先保存失败。");
  await page.unroute(entryRoute);

  // The entry changes elsewhere while the draft waits; coming back, saving must not write the older draft over it.
  await openEntry(page, isMobile, place);
  expect((await request.patch(`${API}/entities/${person.id}`, { data: { summary: "别处写下的新简介。" } })).ok()).toBeTruthy();
  const writes: string[] = [];
  page.on("request", (r) => { if (r.method() === "PATCH") writes.push(r.url()); });
  await openEntry(page, isMobile, person);
  await expect(summary).toHaveValue("这一版先保存失败。");
  if (await save.isEnabled()) await save.click();
  await expect(article.getByText(/这份档案已被更新/)).toBeVisible();
  await expect(save).toBeDisabled();
  expect(writes).toEqual([]);
  await article.getByRole("button", { name: "取消编辑", exact: true }).click();
  await expect(article.getByText("别处写下的新简介。", { exact: true })).toBeVisible();
});

test("FE-A02 at tablet widths local navigation folds before the reading column gets cramped", async ({ page, request, isMobile }, testInfo) => {
  test.skip(isMobile, "The desktop project walks through the tablet widths.");
  const { world, person } = await wikiWorld(request, "断点回归世界");
  const rows = (selector: string) => page.evaluate((query) => new Set([...document.querySelectorAll(query)].filter((node) => node.getClientRects().length).map((node) => Math.round(node.getBoundingClientRect().top))).size, selector);
  for (const width of [760, 768, 820, 900]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(`/worlds/${world.id}?tab=entities&entity=${person.id}`);
    const article = page.locator(".entity-wiki-article");
    await expect(article.getByRole("heading", { name: "林舟", exact: true })).toBeVisible();
    const textWidth = await page.locator(".entity-wiki-summary").evaluate((node) => node.getBoundingClientRect().width);
    expect(textWidth, `Wiki text width at ${String(width)}px`).toBeGreaterThanOrEqual(316);
    expect(await rows(".world-page > .fs-tabs > [role='tablist'] > [role='tab']"), `world tabs wrap at ${String(width)}px`).toBe(1);
    expect(await rows(".entity-wiki-contents a"), `entry contents wrap at ${String(width)}px`).toBe(1);
    const index = page.getByRole("navigation", { name: "档案索引" });
    const picker = page.getByRole("combobox", { name: "当前档案", exact: true });
    expect([await index.isVisible(), await picker.isVisible()].filter(Boolean)).toHaveLength(1);
    const edit = await article.getByRole("button", { name: "编辑档案", exact: true }).boundingBox();
    expect(edit && edit.x >= 0 && edit.x + edit.width <= width).toBeTruthy();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`wiki-${String(width)}.png`) });

    await page.goto(`/assistant?world=${world.id}`);
    await expect(page.getByRole("main", { name: "创作助手对话页面" })).toBeVisible();
    await expect(page.locator(".authoring-desktop-sessions")).toBeHidden();
    await expect(page.locator(".authoring-mobile-sessions")).toBeVisible();
    const chat = await page.locator(".authoring-chat-main").evaluate((node) => node.getBoundingClientRect().width);
    expect(chat, `conversation width at ${String(width)}px`).toBeGreaterThanOrEqual(width / 2);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`assistant-${String(width)}.png`) });
  }
  // Wide desktops keep the standing session column.
  await page.setViewportSize({ width: 1280, height: 844 });
  await page.goto(`/assistant?world=${world.id}`);
  await expect(page.locator(".authoring-desktop-sessions")).toBeVisible();
});

test("FE-A03 field hints and errors are linked to their controls", async ({ page, request, isMobile }) => {
  test.skip(isMobile, "Accessible names and descriptions do not depend on the layout.");
  // TextInput: an address with a hint and a format error; the error and invalid state clear together.
  await page.goto("/settings?section=services");
  const row = page.locator(".provider-row").first();
  await row.getByRole("button", { name: "服务地址与 API 密钥" }).click();
  const address = row.getByRole("textbox", { name: "服务地址", exact: true });
  await expect(address).toHaveAccessibleDescription(/留空使用服务的默认地址/);
  await expect(address).not.toHaveAttribute("aria-invalid", "true");
  await address.fill("invalid-address");
  await expect(address).toHaveAttribute("aria-invalid", "true");
  await expect(address).toHaveAccessibleDescription(/留空使用服务的默认地址[\s\S]*地址需要以 http:\/\/ 或 https:\/\/ 开头/);
  await address.fill("");
  await expect(address).not.toHaveAttribute("aria-invalid", "true");
  await expect(address).not.toHaveAccessibleDescription(/地址需要以/);
  await expect(row.getByLabel(/API 密钥/)).toHaveAccessibleDescription(/离开输入框即保存/);

  // NumberInput: the exchange rate.
  await page.goto("/settings?section=appearance");
  const rate = page.getByRole("spinbutton", { name: "美元换算汇率", exact: true });
  const original = await rate.inputValue();
  await rate.fill("0");
  await expect(rate).toHaveAttribute("aria-invalid", "true");
  await expect(rate).toHaveAccessibleDescription(/1 美元对应多少人民币[\s\S]*请填写大于 0 的换算汇率/);
  await rate.fill(original);
  await expect(rate).not.toHaveAttribute("aria-invalid", "true");
  await expect(rate).toHaveAccessibleDescription(/1 美元对应多少人民币/);

  // Select: where an import goes.
  await page.goto("/import");
  await expect(page.getByRole("combobox", { name: "收录到", exact: true })).toHaveAccessibleDescription(/设定冲突会在审阅中标出/);

  // Group: the description belongs to the option set as a whole.
  await page.goto("/settings?section=agents");
  await expect(page.getByRole("group", { name: "默认工具" })).toHaveAccessibleDescription(/不勾选时使用内置工具/);

  // TextArea: a Wiki profile field.
  const { world, person } = await wikiWorld(request, "表单语义世界");
  await page.goto(`/worlds/${world.id}?tab=entities&entity=${person.id}`);
  const article = page.locator(".entity-wiki-article");
  await article.getByRole("button", { name: "编辑档案", exact: true }).click();
  await expect(article.getByRole("textbox", { name: "初始认知", exact: true })).toHaveAccessibleDescription(/每行一条/);
  await article.getByRole("button", { name: "取消编辑", exact: true }).click();
});

test("FE-A04 long world names stay readable on phones while short ones keep a one-row heading", async ({ page, request }, testInfo) => {
  const names = ["北港群岛编年史：长夜未尽的航海者", "北港群岛编年史：长夜未尽的守灯人", "灰港"];
  const ids = await Promise.all(names.map(async (name) => ((await (await request.post(`${API}/worlds`, { data: { name } })).json()) as { id: string }).id));
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    for (const [index, id] of ids.entries()) {
      await page.goto(`/worlds/${id}`);
      const heading = page.locator(".world-page-heading h1");
      await expect(heading).toHaveText(names[index]);
      const layout = await heading.evaluate((h1) => {
        const box = h1.getBoundingClientRect();
        const actions = document.querySelector(".world-page-actions")?.getBoundingClientRect();
        const range = document.createRange();
        range.selectNodeContents(h1);
        return {
          // Every rendered line of the name lies inside the heading: no ellipsis, no clamped line (glyph boxes may
          // overhang a tight line-height by a pixel or two, so a line counts by its middle).
          clipped: [...range.getClientRects()].some((line) => line.right > box.right + 1 || (line.top + line.bottom) / 2 > box.bottom),
          lines: Math.round(box.height / parseFloat(getComputedStyle(h1).lineHeight)),
          sameRow: actions !== undefined && actions.top < box.bottom && actions.bottom > box.top,
          overflow: document.documentElement.scrollWidth > innerWidth,
        };
      });
      expect(layout.clipped, `${names[index]} at ${String(width)}px`).toBe(false);
      expect(layout.overflow).toBe(false);
      if (index === 2) expect(layout).toMatchObject({ lines: 1, sameRow: true });
      else expect(layout.sameRow).toBe(false);
      if (index === 0) await page.screenshot({ path: testInfo.outputPath(`world-heading-${String(width)}.png`) });
    }
  }
});

test("FE-A05 common touch controls reach the shared 40px hit size without overlapping", async ({ page, request, isMobile }, testInfo) => {
  test.skip(!isMobile, "Touch hit sizes are checked with the phone project.");
  const sample = await (await request.post(`${API}/samples/gray-harbor/install?fresh=true`)).json() as { world_id: string };
  const entity = (await (await request.get(`${API}/worlds/${sample.world_id}/entities`)).json() as Entity[]).find((item) => item.status !== "archived");
  const measure = async (label: string, locator: ReturnType<Page["getByRole"]>) => {
    const box = await locator.boundingBox();
    expect(box, label).not.toBeNull();
    expect(box!.width, `${label} width`).toBeGreaterThanOrEqual(40);
    expect(box!.height, `${label} height`).toBeGreaterThanOrEqual(40);
    return { label, ...box! };
  };
  const apart = (boxes: { label: string; x: number; y: number; width: number; height: number }[]) => {
    for (const a of boxes) for (const b of boxes) if (a !== b) {
      const overlap = a.x < b.x + b.width && a.x + a.width > b.x && a.y < b.y + b.height && a.y + a.height > b.y;
      expect(overlap, `${a.label} overlaps ${b.label}`).toBe(false);
    }
  };
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/");
    apart([
      await measure("打开导航", page.getByRole("button", { name: "打开导航", exact: true })),
      await measure("继续创作", page.getByRole("link", { name: "继续创作", exact: true })),
    ]);
    await page.goto(`/worlds/${sample.world_id}?tab=entities&entity=${String(entity?.id)}`);
    apart([
      await measure("打开导航", page.getByRole("button", { name: "打开导航", exact: true })),
      await measure("世界操作", page.getByRole("button", { name: "世界操作", exact: true })),
      await measure("新建剧本", page.getByRole("link", { name: "新建剧本", exact: true })),
    ]);
    await measure("编辑档案", page.locator(".entity-wiki-article").getByRole("button", { name: "编辑档案", exact: true }));
    await page.screenshot({ path: testInfo.outputPath(`touch-${String(width)}.png`) });
  }
});
