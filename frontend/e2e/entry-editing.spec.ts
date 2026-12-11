import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import type { JsonObject } from "@fireside/domain";
import { crc32, deflateSync } from "node:zlib";
import { API, openGame, openPanel, sampleVersion, watchErrors } from "./helpers";

const stamp = () => Date.now().toString(36);

interface Entity {
  id: string;
  name: string;
  attributes: JsonObject;
  body_markdown: string;
}

interface WorldRef {
  id: string;
}

interface MarkdownImport {
  created: string[];
}

interface CreatedModule {
  module: { id: string; world_id: string; front_page_id: string; revision: number };
}

interface ModuleResource {
  snapshot_id: string;
  document_id: string;
}

interface SampleInstall {
  module_version_id: string;
}

interface EntityAliases {
  aliases: string[];
}

interface RuleRef {
  world_id: string;
}

interface MediaPayload {
  id: string;
  key: string;
  focus: { x: number; y: number; s: number } | null;
  image: { key: string; width: number; height: number; face: string } | null;
}

const readEntity = async (request: APIRequestContext, id: string): Promise<Entity> => await (await request.get(`${API}/entities/${id}`)).json();

test("Custom attributes round-trip without changing nested and falsy values", async ({ page, request }) => {
  const errors = watchErrors(page);
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name: `Records ${stamp()}` } })).json();
  const attributes = { "rumors": ["fire", "haunting"], "coordinates": { x: 3 }, "sealed": false, "year": 1200 };

  const item: Entity = await (await request.post(`${API}/worlds/${world.id}/entities`, { data: {
    name: "Old Ledger", doc_type: "item", attributes,
  } })).json();

  await page.goto(`/worlds/${world.id}?doc=${item.id}`);
  await page.getByTestId("document-header").getByRole("button", { name: /属性/ }).click();
  await page.getByRole("button", { name: "添加自定义属性" }).click();
  await page.getByRole("textbox", { name: "新属性名" }).fill("custodian");
  await page.getByRole("textbox", { name: "新属性名" }).press("Tab");
  const newValue = page.getByRole("textbox", { name: "新属性值" });
  await newValue.fill("阿澈");
  await newValue.press("Enter");
  await expect.poll(async () => (await readEntity(request, item.id)).attributes).toEqual({
    ...attributes, "custodian": "阿澈",
  });
  await page.reload();
  await page.getByTestId("document-header").getByRole("button", { name: /属性/ }).click();
  await expect(page.getByRole("textbox", { name: "custodian的值" })).toHaveValue("阿澈");
  await page.getByRole("button", { name: "删除属性 custodian" }).click();
  await expect.poll(async () => (await readEntity(request, item.id)).attributes).toEqual({ ...attributes });
  expect(errors).toEqual([]);
});

test("Reject invalid property names and restore cancelled renames", async ({ page, request }) => {
  const { world, entity } = await proseEntry(request, "记录");
  const original = { "affiliation": "council", "clue": "brass key" };
  const setup = await request.patch(`${API}/entities/${entity.id}`, { data: { doc_type: "item", attributes: original } });
  expect(setup.ok()).toBe(true);
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  await page.getByTestId("document-header").getByRole("button", { name: /属性/ }).click();
  const name = page.getByRole("textbox", { name: "属性名", exact: true }).first();

  for (const invalid of ["clue", ""]) {
    await name.fill(invalid);
    await name.press("Enter");
    await expect(page.getByRole("alert")).toBeVisible();
    await name.press("Escape");
    await expect(name).toHaveValue("affiliation");
    await expect(page.getByRole("textbox", { name: "affiliation的值" })).toHaveValue("council");
  }

  await name.fill("allegiance");
  await name.press("Enter");
  await expect.poll(async () => (await readEntity(request, entity.id)).attributes).toEqual({ "allegiance": "council", "clue": "brass key" });
});

test("Disable editing while a document deletion awaits confirmation", async ({ page, request }) => {
  const { world, entity } = await proseEntry(request, "将要删除的文档");
  const url = `${API}/entities/${entity.id}`;
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  await expect(page.getByRole("textbox", { name: "正文", exact: true })).toHaveText("将要删除的文档");
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**${url}`, async route => {
    if (route.request().method() === "DELETE") await pending;
    await route.continue();
  });

  try {
    await page.getByRole("button", { name: "文档操作" }).click();
    await page.getByRole("menuitem", { name: "删除文档" }).click();
    await expect(page.getByRole("textbox", { name: "标题" })).toBeDisabled();
    await expect(page.getByRole("textbox", { name: "正文", exact: true })).toHaveAttribute("contenteditable", "false");
    await expect(page.getByRole("toolbar", { name: "正文格式" }).getByRole("button", { name: "粗体" })).toBeDisabled();
  } finally { release(); }

  await expect.poll(async () => (await request.get(`${API}/entities/${entity.id}`)).status()).toBe(404);
  await expect(page.getByRole("treeitem", { name: /灰港/ })).toHaveCount(0);
});

test("A referenced character can be overridden and restored in the module", async ({ page, request }) => {
  const { world, entity } = await proseEntry(request, "阿澈在码头长大。");
  const character = await request.patch(`${API}/entities/${entity.id}`, { data: { doc_type: "character", attributes: { "health": "40/40" } } });
  expect(character.ok()).toBe(true);
  const created: CreatedModule = await (await request.post(`${API}/modules`, { data: { title: `Snowfall ${stamp()}`, source_world_id: world.id } })).json();
  const rows: ModuleResource[] = await (await request.get(`${API}/modules/${created.module.id}/resources`)).json();
  const initial: Entity[] = await (await request.get(`${API}/worlds/${created.module.world_id}/entities`)).json();
  expect(initial.map(doc => doc.id)).toEqual([created.module.front_page_id]);
  const response = await request.post(`${API}/modules/${created.module.id}/references`, {data: rows[0]});
  expect(response.ok()).toBe(true);
  const reference: Entity = await response.json();
  await page.goto(`/modules/${created.module.id}?doc=${reference.id}`);
  await page.getByTestId("document-header").getByRole("button", { name: /属性/ }).click();
  const health = page.getByRole("textbox", { name: "health的值", exact: true });
  await expect(health).toHaveValue("40/40");
  await health.fill("32/40");
  await expect.poll(async () => (await readEntity(request, reference.id)).attributes).toEqual({ "health": "32/40" });
  await page.reload();
  await page.getByTestId("document-header").getByRole("button", { name: /属性/ }).click();
  await expect(health).toHaveValue("32/40");
  expect((await readEntity(request, entity.id)).attributes).toEqual({ "health": "40/40" });
  await page.getByRole("region", { name: "文档属性" }).getByRole("button", { name: "收起" }).click();
  await page.getByRole("button", {name: "查看来源"}).click();
  await page.getByRole("button", {name: "恢复世界版本"}).click();
  await page.getByTestId("document-header").getByRole("button", { name: /属性/ }).click();
  await expect(health).toHaveValue("40/40");
});

interface DocFrame {
  type: string;
  sub?: string;
  entity_id?: string;
  update?: string;
  code?: string;
  fatal?: boolean | null;
}

/** Playwright delivers text frames as string and binary frames as Buffer. */
function isTextFrame(message: string | Buffer): message is string {
  return typeof message === "string";
}

/** A document frame of the realtime socket: `doc.*` frames and errors of document subscriptions (`d…` keys). */
function docFrame(message: string | Buffer): DocFrame | null {
  if (!isTextFrame(message)) return null;

  try {
    const frame: DocFrame = JSON.parse(message);

    return frame.type.startsWith("doc.") || (frame.type === "error" && Boolean(frame.sub?.startsWith("d"))) ? frame : null;
  } catch {
    return null;
  }
}

/** Hold document frames on the realtime socket at the network boundary; authentication and other topics pass through. */
async function bodyWire(page: Page) {
  let paused = false;
  const writes: number[] = [];
  const sent: DocFrame[] = [];
  const received: DocFrame[] = [];
  let delayed: (() => void)[] = [];
  await page.routeWebSocket("**/api/v1/ws", socket => {
    const server = socket.connectToServer();
    const forward = (send: () => void) => { if (paused) delayed.push(send); else send(); };

    socket.onMessage(message => {
      const frame = docFrame(message);

      if (frame) sent.push(frame);

      if (frame?.type !== "doc.update") {
        server.send(message);

        return;
      }

      writes.push(Buffer.from(frame.update ?? "", "base64").length);
      forward(() => server.send(message));
    });
    server.onMessage(message => {
      const frame = docFrame(message);

      if (!frame) {
        socket.send(message);

        return;
      }

      received.push(frame);
      forward(() => socket.send(message));
    });
    socket.onClose(() => { delayed = []; server.close(); });
  });

  return {
    /** Decoded sizes of the Loro updates the page pushed. */
    writes,
    sent,
    received,
    pause() { paused = true; },
    resume() { paused = false; delayed.splice(0).forEach(send => send()); },
    /** Drop the held frames, as a connection that died with them would. */
    reconnect() { paused = false; delayed = []; },
  };
}

interface StoredDraft {
  key: string;
  bytes: boolean;
  size: number;
}

/** Open the page's draft database with the schema the application creates, whichever side opens it first. */
function openDrafts(page: Page) {
  return page.evaluate(() => new Promise<void>((resolve, reject) => {
    const open = indexedDB.open("fireside-document-drafts", 1);
    open.onupgradeneeded = () => {
      for (const store of ["drafts", "aside"]) open.result.createObjectStore(store, { keyPath: "id" }).createIndex("key", "key");
    };

    open.onsuccess = () => { open.result.close(); resolve(); };

    open.onerror = () => { reject(open.error ?? new Error("IndexedDB unavailable")); };
  }));
}

/** The body drafts this browser keeps in IndexedDB, as stored: whether each holds raw bytes, and how many. */
async function storedDrafts(page: Page, store: "drafts" | "aside" = "drafts"): Promise<StoredDraft[]> {
  await openDrafts(page);

  return page.evaluate(name => new Promise<StoredDraft[]>((resolve, reject) => {
    const open = indexedDB.open("fireside-document-drafts", 1);
    open.onsuccess = () => {
      const request = open.result.transaction(name).objectStore(name).getAll();
      request.onsuccess = () => {
        const records: { key: string; update: unknown }[] = request.result;
        open.result.close();
        resolve(records.map(record => ({ key: record.key, bytes: record.update instanceof Uint8Array, size: record.update instanceof Uint8Array ? record.update.length : 0 })));
      };

      request.onerror = () => { reject(request.error ?? new Error("IndexedDB read failed")); };
    };

    open.onerror = () => { reject(open.error ?? new Error("IndexedDB unavailable")); };
  }), store);
}

/** Store a body draft record directly, the way a damaged or foreign writer might have left it. */
async function plantDraft(page: Page, key: string, update: number[] | string) {
  await openDrafts(page);
  await page.evaluate(([draftKey, value]) => new Promise<void>((resolve, reject) => {
    const open = indexedDB.open("fireside-document-drafts", 1);
    open.onsuccess = () => {
      const tx = open.result.transaction("drafts", "readwrite");
      tx.objectStore("drafts").put({ id: `${draftKey}|planted`, key: draftKey, update: Array.isArray(value) ? Uint8Array.from(value) : value, stamp: "planted:1" });
      tx.oncomplete = () => { open.result.close(); resolve(); };

      tx.onerror = () => { reject(tx.error ?? new Error("IndexedDB write failed")); };
    };

    open.onerror = () => { reject(open.error ?? new Error("IndexedDB unavailable")); };
  }), [key, update] as const);
}

async function proseEntry(request: APIRequestContext, body: string) {
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name: `Collaboration ${stamp()}` } })).json();
  const imported = await request.post(`${API}/worlds/${world.id}/entries/markdown`, { data: { files: [{filename: "灰港.md", text: body}] } });
  expect(imported.ok()).toBe(true);
  const { created }: MarkdownImport = await imported.json();
  const entity = await readEntity(request, created[0]);

  return { world, entity };
}

/** Select a run of text inside one paragraph with the keyboard, the way an author does. */
async function selectWithKeys(page: Page, paragraph: number, start: number, length: number) {
  await page.locator("[data-testid='document-text'] > *").nth(paragraph).click();
  await page.keyboard.press("Home");

  for (let index = 0; index < start; index += 1) await page.keyboard.press("ArrowRight");

  for (let index = 0; index < length; index += 1) await page.keyboard.press("Shift+ArrowRight");
}

const selectedText = (page: Page) => page.evaluate(() => getSelection()?.toString() ?? "");

test("Formatting preserves keyboard focus, selections, undo and serialized Markdown", async ({ page, request }) => {
  const errors = watchErrors(page);
  const { world, entity } = await proseEntry(request, "第一段写灰港。\n\n第二段写码头。");
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  const bar = page.getByRole("toolbar", { name: "正文格式" });
  const body = page.getByTestId("document-text");

  await selectWithKeys(page, 0, 4, 2);
  await expect.poll(() => selectedText(page)).toBe("灰港");
  // Right under the bar there is no room above the selection: its selection tools open below it instead of covering the bar.
  const selection = page.getByRole("toolbar", { name: "选区操作" });
  await expect(selection).toBeVisible();
  await expect.poll(async () => {
    const [tools, panel] = await Promise.all([bar.boundingBox(), selection.boundingBox()]);

    return tools && panel ? panel.y - (tools.y + tools.height) : -1;
  }).toBeGreaterThanOrEqual(0);

  await bar.getByRole("button", { name: "粗体" }).click();
  await expect(bar.getByRole("button", { name: "粗体" })).toHaveAttribute("aria-pressed", "true");
  await expect.poll(() => selectedText(page)).toBe("灰港");
  await expect(page.getByTestId("document-text")).toBeFocused();

  // Keyboard only: Alt+F10 reaches the bar, arrows open and walk the style menu, and the keys are back in the text at once.
  await page.keyboard.press("Alt+F10");
  await expect(bar.getByRole("button", { name: "段落样式：正文" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "一级标题" })).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "二级标题" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("document-text")).toBeFocused();
  await expect(body.locator("h2")).toHaveText("第一段写灰港。");
  await expect(body.locator("p")).toHaveText(["第二段写码头。"]);
  await expect(bar.getByRole("button", { name: "段落样式：二级标题" })).toBeVisible();
  await expect.poll(() => selectedText(page)).toBe("灰港");

  await page.keyboard.press("Control+Z");
  await expect(body.locator("h2")).toHaveCount(0);
  await expect(body.locator("strong")).toHaveText("灰港");
  await page.keyboard.press("Control+Shift+Z");
  await expect(body.locator("h2")).toHaveText("第一段写灰港。");

  // Arrows move along the bar; Escape goes back to the text without changing anything.
  await page.keyboard.press("Alt+F10");
  await expect(bar.getByRole("button", { name: "段落样式：二级标题" })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(bar.getByRole("button", { name: "粗体" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("document-text")).toBeFocused();
  await expect.poll(() => selectedText(page)).toBe("灰港");
  await expect(bar.getByRole("button", { name: "粗体" })).toHaveAttribute("aria-pressed", "true");

  await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe("## 第一段写**灰港**。\n\n第二段写码头。");
  await page.reload();
  await expect(page.locator("[data-testid='document-text'] h2 strong")).toHaveText("灰港");
  expect(errors).toEqual([]);
});

test("Insert and edit tables with the toolbar and slash menu", async ({ page, request }) => {
  const errors = watchErrors(page);
  const { world, entity } = await proseEntry(request, "港口的规矩。\n\n末段。");
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  const bar = page.getByRole("toolbar", { name: "正文格式" });
  const body = page.getByTestId("document-text");

  const tableAction = async (name: string) => {
    await bar.getByRole("button", { name: "表格" }).click();
    await page.getByRole("menuitem", { name }).click();
  };

  // A selection is never replaced: the table goes below the paragraph that holds it, and the keys are in its first cell at once.
  await selectWithKeys(page, 0, 0, 2);
  await tableAction("插入表格");
  await expect(page.getByTestId("document-text")).toBeFocused();
  await expect(body.locator("> *")).toHaveCount(3);
  await expect(body.locator("> p").first()).toHaveText("港口的规矩。");
  await page.keyboard.type("名称");
  await page.keyboard.press("Tab");
  await page.keyboard.type("数值");
  const table = body.locator("table");
  const header = table.locator("tr").first().locator("th");
  await expect(table.locator("tr")).toHaveCount(3);
  // Row and column actions apply where the caret is.
  await table.locator("tr").nth(1).locator("td").first().click();
  await tableAction("在下方插入行");
  await expect(table.locator("tr")).toHaveCount(4);
  await tableAction("在右侧插入列");
  await expect(header).toHaveCount(4);
  await expect(header).toHaveText(["名称", "", "数值", ""]);
  await table.locator("tr").nth(2).locator("td").nth(1).click();
  await tableAction("删除所在列");
  await expect(header).toHaveText(["名称", "数值", ""]);
  await table.locator("tr").last().locator("td").first().click();
  await tableAction("删除所在行");
  await expect(table.locator("tr")).toHaveCount(3);
  await expect(header).toHaveText(["名称", "数值", ""]);
  // No table inside a table.
  await bar.getByRole("button", { name: "表格" }).click();
  await expect(page.getByRole("menuitem", { name: "插入表格" })).toBeDisabled();
  await page.keyboard.press("Escape");
  // A click moves the caret when the browser reports the new selection, a moment later; the menu shows when it has left the table.
  await body.locator("> p").last().click();
  await bar.getByRole("button", { name: "表格" }).click();
  await expect(page.getByRole("menuitem", { name: "插入表格" })).toBeEnabled();
  // Escape closes the menu; a second one gives the keys back to the text, at the end of the paragraph just clicked.
  await page.keyboard.press("Escape");
  await expect(bar.getByRole("button", { name: "表格" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("document-text")).toBeFocused();

  // The `/` menu replaces the empty line it was typed on.
  await page.keyboard.press("Enter");
  await page.keyboard.type("/分隔线");
  await page.keyboard.press("Enter");
  await expect(body.locator("> hr")).toHaveCount(1);
  await expect(body.locator("> *").last()).toHaveJSProperty("tagName", "P");

  await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toMatch(/^港口的规矩。\n{2,}\| 名称 +\| 数值 +\| +\|\n\| -+ \| -+ \| -+ \|\n(\| +\| +\| +\|\n){1}\| +\| +\| +\|\n{2,}末段。\n\n---/);
  await page.reload();
  await expect(page.locator("[data-testid='document-text'] table tr")).toHaveCount(3);
  expect(errors).toEqual([]);
});

test("Typing and IME composition retain the caret during synchronization", async ({ page, request }) => {
  const errors = watchErrors(page);
  const { world, entity } = await proseEntry(request, "灯塔");
  const wire = await bodyWire(page);
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  const body = page.getByTestId("document-text");
  await body.click();
  await page.keyboard.press("Control+End");

  wire.pause();
  await page.keyboard.type("在雾里");
  await expect(page.getByText("保存中…", { exact: true })).toBeVisible();
  await page.keyboard.type("只亮");
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Input.imeSetComposition", { text: "ban", selectionStart: 3, selectionEnd: 3 });
  await cdp.send("Input.insertText", { text: "半边" });
  wire.resume();
  await page.keyboard.type("。");
  await expect(body).toHaveText("灯塔在雾里只亮半边。");
  await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe("灯塔在雾里只亮半边。");
  await page.keyboard.type("夜里");
  await expect(body).toHaveText("灯塔在雾里只亮半边。夜里");
  expect(errors).toEqual([]);
});

test("The GM reads frozen module and rule documents without editing controls", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  await openGame(page, versionId, { GM: "me" });
  await openPanel(page, "模组");
  await page.getByRole("searchbox", { name: "搜索模组文档" }).fill("人物 / 方小满");
  const entry = page.locator("details[data-testid='book-entry']").filter({ has: page.locator("summary", { hasText: "人物 / 方小满" }) });
  await entry.locator("summary").click();
  await expect(entry.getByRole("textbox")).toHaveAttribute("aria-readonly", "true");
  await expect(page.getByRole("toolbar", { name: "正文格式" })).toHaveCount(0);
  await page.getByText("查阅规则文档", { exact: true }).click();
  const rules = page.getByRole("textbox", { name: "规则正文" });
  await rules.getByRole("link", { name: "D20 Tests", exact: true }).first().click();
  await expect(rules.getByRole("heading", { name: "D20 Tests", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "返回规则首页" }).click();
  await expect(rules.getByRole("heading", { name: "Core Rules" })).toBeVisible();
  await page.getByLabel("查询内容").fill("attack");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await expect(page.locator("details[open]").filter({ has: page.getByLabel("查询内容") })).toContainText(/Playing the Game|Rules Glossary/);
});

test("Disconnected editors merge incremental changes without overwriting another author", async ({ browser, page, request }) => {
  const padding = "无人改动的档案。".repeat(800);
  const { world, entity } = await proseEntry(request, `灯塔\n\n码头\n\n${padding}`);
  const wire = await bodyWire(page);
  const url = `/worlds/${world.id}?doc=${entity.id}`;
  const peer = await browser.newPage();

  try {
    await page.goto(url);
    await peer.goto(page.url());
    const body = page.getByRole("textbox", { name: "正文", exact: true });
    const other = peer.getByRole("textbox", { name: "正文", exact: true });
    await expect(body.locator("p").nth(1)).toHaveText("码头");
    await expect(other.locator("p").nth(1)).toHaveText("码头");
    wire.pause();
    await body.locator("p").first().click();
    await page.keyboard.press("End");
    await page.keyboard.insertText("亮了😀");
    await other.locator("p").first().click();
    await peer.keyboard.press("Home");
    await peer.keyboard.insertText("旧");
    await other.locator("p").nth(1).click();
    await peer.keyboard.press("End");
    await peer.keyboard.insertText("下雨");
    await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown.startsWith("旧灯塔\n\n码头下雨")).toBe(true);
    wire.resume();

    for (const editor of [body, other]) await expect(editor.locator("p").first()).toHaveText("旧灯塔亮了😀");
    await expect(body.locator("p").nth(1)).toHaveText("码头下雨");
    await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe(`旧灯塔亮了😀\n\n码头下雨\n\n${padding}`);
    expect(wire.writes.length).toBeGreaterThan(0);
    expect(wire.writes.every(length => length < 1000)).toBe(true);
    // Undo removes this author's insertion while preserving the other writer's text.
    await body.locator("p").first().click();
    await page.keyboard.press("Control+z");
    await expect(other.locator("p").first()).toHaveText("旧灯塔");
    await page.reload();
    await expect(body.locator("p").first()).toHaveText("旧灯塔");
  } finally { await peer.close(); }
});

test("Reload restores pending updates and preserves formatted document links", async ({ page, request }) => {
  const { world, entity } = await proseEntry(request, "**[[码头]]**\n\n灯塔");
  const wire = await bodyWire(page);
  const url = `/worlds/${world.id}?doc=${entity.id}`;
  await page.goto(url);
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await expect(body.locator("strong [data-document-target]")).toHaveText("码头");
  wire.pause();
  await body.locator("p").nth(1).click();
  await page.keyboard.press("End");
  await page.keyboard.insertText("停电");
  await expect(page.getByText("保存中…", { exact:true })).toBeVisible();
  // The unsent edit is kept as raw Loro bytes in IndexedDB, not as text in session storage.
  await expect.poll(() => storedDrafts(page)).toEqual([{ key: `author:${world.id}:${entity.id}`, bytes: true, size: expect.any(Number) }]);
  expect(await page.evaluate(() => sessionStorage.getItem("fireside.document-body"))).toBeNull();
  wire.reconnect();
  await page.reload();
  await expect(body.locator("p").nth(1)).toHaveText("灯塔停电");
  await expect(body.locator("strong [data-document-target]")).toHaveText("码头");
  await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe("**[[码头]]**\n\n灯塔停电");
  // Once the server has stored the merged edit, the draft is gone.
  await expect.poll(() => storedDrafts(page)).toEqual([]);
});

test("Unsent edits of a tab that crashed are merged when the document opens in another tab", async ({ context, page, request }) => {
  const { world, entity } = await proseEntry(request, "灯塔");
  const wire = await bodyWire(page);
  const url = `/worlds/${world.id}?doc=${entity.id}`;
  await page.goto(url);
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await expect(body).toHaveText("灯塔");
  wire.pause();
  await body.click();
  await page.keyboard.press("End");
  await page.keyboard.insertText("熄灭");
  await expect.poll(async () => (await storedDrafts(page)).length).toBe(1);
  // The tab dies without unloading: no frame it held reaches the server, and its session storage goes with it.
  wire.reconnect();
  await page.close({ runBeforeUnload: false });
  expect((await readEntity(request, entity.id)).body_markdown).toBe("灯塔");

  const next = await context.newPage();
  await next.goto(url);
  await expect(next.getByRole("textbox", { name: "正文", exact: true })).toHaveText("灯塔熄灭");
  await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe("灯塔熄灭");
  await expect.poll(() => storedDrafts(next)).toEqual([]);
  await expect(next.getByText("已保存", { exact: true })).toBeVisible();
});

test("An unreadable stored draft is set aside with a notice the author can dismiss", async ({ page, request }) => {
  const { world, entity } = await proseEntry(request, "灯塔");
  const key = `author:${world.id}:${entity.id}`;
  await page.goto(`/worlds/${world.id}`);
  await plantDraft(page, key, [1, 2, 3, 4]);
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  const notice = page.getByText("此设备上的一份正文草稿已损坏，无法读取，已单独保留，不会并入正文。");
  await expect(notice).toBeVisible();
  // The body is the server's, and editing goes on.
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await expect(body).toHaveText("灯塔");
  await expect.poll(() => storedDrafts(page, "aside")).toEqual([{ key, bytes: true, size: 4 }]);
  expect(await storedDrafts(page)).toEqual([]);
  await body.click();
  await page.keyboard.press("End");
  await page.keyboard.insertText("亮了");
  await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe("灯塔亮了");

  // The notice stays across reloads until the author dismisses it.
  await page.reload();
  await expect(notice).toBeVisible();
  await page.getByRole("button", { name: "丢弃", exact: true }).click();
  await expect(notice).toHaveCount(0);
  await expect.poll(() => storedDrafts(page, "aside")).toEqual([]);
  await page.reload();
  await expect(body).toHaveText("灯塔亮了");
  await expect(notice).toHaveCount(0);
});

test("A deleted document stops syncing for good and keeps the unsent edit on the device", async ({ page, request }) => {
  const { world, entity } = await proseEntry(request, "灯塔");
  const wire = await bodyWire(page);
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await expect(body).toHaveText("灯塔");
  wire.pause();
  await body.click();
  await page.keyboard.press("End");
  await page.keyboard.insertText("塌了");
  await expect.poll(async () => (await storedDrafts(page)).length).toBe(1);
  expect((await request.delete(`${API}/entities/${entity.id}`)).ok()).toBe(true);
  wire.resume();

  await expect(page.getByText("这份文档已被删除，正文无法再保存。尚未保存的修改仍留在此设备上。")).toBeVisible();
  await expect(page.getByTestId("editor-saved")).toHaveText("正文无法保存");
  await expect(body).toHaveAttribute("contenteditable", "false");
  const failures = wire.received.filter(frame => frame.type === "error");
  expect(failures.some(frame => frame.code === "E_NOT_FOUND" && frame.fatal === true)).toBe(true);
  // No retry loop: the subscription is not attempted again.
  const subscribes = wire.sent.filter(frame => frame.type === "doc.subscribe").length;
  await page.waitForTimeout(3000);
  expect(wire.sent.filter(frame => frame.type === "doc.subscribe")).toHaveLength(subscribes);
  expect(await storedDrafts(page)).toEqual([{ key: `author:${world.id}:${entity.id}`, bytes: true, size: expect.any(Number) }]);
});

test("The first edit of an empty document is saved", async ({ page, request }) => {
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name: `Empty ${stamp()}` } })).json();
  const entity: Entity = await (await request.post(`${API}/worlds/${world.id}/entities`, { data: { name: "空白页", doc_type: "item" } })).json();
  expect(entity.body_markdown).toBe("");
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await expect(page.getByText("已保存", { exact: true })).toBeVisible();
  await body.click();
  await page.keyboard.insertText("第一行");
  await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe("第一行");
  await expect(page.getByText("已保存", { exact: true })).toBeVisible();
  await page.reload();
  await expect(body).toHaveText("第一行");
});

test("Editing an adjacent paragraph preserves imported Markdown images", async ({ page, request }) => {
  const source = "# 港口\n\n旧地图\n\n![地图](map.png)\n\n灯塔";
  const { world, entity } = await proseEntry(request, source);
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await expect(body.locator("pre")).toHaveText("![地图](map.png)");
  await expect(body.locator("h1")).toHaveText("港口");
  await body.locator("p").last().click();
  await page.keyboard.press("End");
  await page.keyboard.insertText("😀");
  await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe(source + "😀");
});

test("Concurrent replacements converge after reconnect and refresh", async ({ browser, page, request }) => {
  const { world, entity } = await proseEntry(request, "旧地名");
  const wire = await bodyWire(page);
  const peer = await browser.newPage();

  try {
    await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
    await peer.goto(page.url());
    const body = page.getByRole("textbox", { name: "正文", exact: true });
    const other = peer.getByRole("textbox", { name: "正文", exact: true });
    await expect(body).toHaveText("旧地名");
    await expect(other).toHaveText("旧地名");
    wire.pause();

    for (const [window, editor, text] of [[page, body, "灰港"], [peer, other, "雾港"]] as const) {
      await editor.click();
      await window.keyboard.press("Home");
      await window.keyboard.press("Shift+End");
      await window.keyboard.insertText(text);
    }

    await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe("雾港");
    wire.resume();
    await expect(body).toHaveText(/^(灰港雾港|雾港灰港)$/);
    const merged = await body.innerText();
    await expect(other).toHaveText(merged);
    await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe(merged);
    await peer.reload();
    await expect(other).toHaveText(merged);
  } finally { await peer.close(); }
});

test("Metadata retries submit only the fields changed by the author", async ({ browser, page, request }) => {
  const { world, entity } = await proseEntry(request, "灯塔");
  const peer = await browser.newPage();
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });

  try {
    await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
    await peer.goto(page.url());
    const body = peer.getByRole("textbox", { name: "正文", exact: true });
    await expect(body).toHaveText("灯塔");
    const patches: JsonObject[] = [];
    await page.route(`**${API}/entities/${entity.id}`, async route => {
      if (route.request().method() === "PATCH") {
        patches.push(route.request().postDataJSON());

        if (patches.length === 1) await hold;
      }

      await route.continue();
    });
    await page.getByRole("textbox", { name: "标题" }).fill("旧塔");
    await expect.poll(() => patches.length).toBe(1);
    await body.click();
    await peer.keyboard.press("End");
    await peer.keyboard.insertText("亮了");
    await expect.poll(async () => (await readEntity(request, entity.id)).body_markdown).toBe("灯塔亮了");
    release();
    await expect.poll(() => patches.length).toBe(2);
    await expect(page.getByText("已保存", { exact: true })).toBeVisible();
    expect(patches.every(patch => !("body_document" in patch) && !("body_markdown" in patch))).toBe(true);
    const saved = await (await request.get(`${API}/entities/${entity.id}`)).json();
    expect(saved).toMatchObject({ body_markdown: "灯塔亮了", name: "旧塔" });
  } finally { release(); await peer.close(); }
});

test("The GM can read an unlisted public creature at the table", async ({page, request}) => {
  const sample: SampleInstall = await (await request.post(`${API}/play/samples/sunken-belfry`)).json();
  await openGame(page, sample.module_version_id, {GM: "me"});
  const requests: string[] = [];
  page.on("request", req => { if (req.url().includes("/world-documents")) requests.push(req.url()); });
  await openPanel(page, "模组");
  await expect(page.getByText("查阅世界资料", {exact:true})).toBeVisible();
  expect(requests).toEqual([]);
  await page.getByText("查阅世界资料", {exact:true}).click();
  await page.getByLabel("搜索世界资料").fill("Aboleth");
  await page.getByRole("button", {name:"搜索", exact:true}).click();
  await page.getByRole("button", {name:/^Aboleth /}).click();
  await expect(page.getByRole("textbox", {name:"资料正文"})).toContainText("Tentacle");
});

test("Imported underscore italics render directly in the editor and system fields stay inline", async ({ page, request }) => {
  const errors = watchErrors(page);
  const { world, entity } = await proseEntry(request, "_**Surprise.**_ A _story_, __bold__, （_斜体_）, and under_score.");
  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await expect(body.locator("strong")).toHaveText(["Surprise.", "bold"]);
  await expect(body.locator("em")).toHaveText(["Surprise.", "story", "斜体"]);
  await expect(body).toContainText("under_score");
  await expect(page.getByRole("radiogroup", { name: "正文模式" })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "文档属性" })).toHaveCount(0);
  await expect(page.getByRole("dialog", { name: "文档属性" })).toHaveCount(0);
  await page.getByRole("button", { name: "别名", exact: true }).click();
  const aliasInput = page.getByRole("textbox", { name: "添加别名" });
  await aliasInput.fill("旧港");
  await aliasInput.press("Enter");
  await expect(page.getByText("旧港", { exact: true })).toBeVisible();
  await expect.poll(async () => {
    const current: EntityAliases = await (await request.get(`${API}/entities/${entity.id}`)).json();

    return current.aliases;
  }).toEqual(["旧港"]);
  expect(errors).toEqual([]);
});

test("Same-named documents in different folders bind by entityId and pasted Markdown parses into rich nodes", async ({ page, request }) => {
  const errors = watchErrors(page);
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name: "群岛" } })).json();

  const imported: MarkdownImport = await (await request.post(`${API}/worlds/${world.id}/entries/markdown`, {
    data: {
      files: [
        { filename: "第一章/地图.md", text: "北海礁石。" },
        { filename: "第二章/地图.md", text: "南湾暗流。" },
        { filename: "航海志.md", text: "参考 [[第一章/地图]] 与 [[第二章/地图|南图]]。" },
      ],
    },
  })).json();

  const [ch1Id, ch2Id, journalId] = imported.created;

  await page.goto(`/worlds/${world.id}?doc=${journalId}`);
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await expect(body.locator(`[data-document-entity-id="${ch1Id}"]`)).toHaveText("地图");
  await expect(body.locator(`[data-document-entity-id="${ch2Id}"]`)).toHaveText("南图");

  // Ctrl+Click bound entityId link jumps straight to Chapter 2's Map even though Chapter 1 also has "地图".
  await body.locator(`[data-document-entity-id="${ch2Id}"]`).click({ modifiers: ["Control"] });
  await expect(page).toHaveURL(new RegExp(`doc=${ch2Id}`));
  await expect(body).toContainText("南湾暗流。");

  // Paste plain-text Markdown directly into the live Loro editor.
  await body.click();
  await page.keyboard.press("End");
  await page.keyboard.press("Enter");
  await body.evaluate((el) => {
    const data = new DataTransfer();
    data.setData("text/plain", "## 航线记录\n\n注意 **暗礁** 与 [[第一章/地图]]。");
    el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
  });
  await expect(body.locator("h2")).toHaveText("航线记录");
  await expect(body.locator("strong")).toHaveText("暗礁");
  await expect(body.locator('[data-document-target="第一章/地图"]')).toHaveText("地图");
  await expect.poll(async () => (await readEntity(request, ch2Id)).body_markdown).toContain("## 航线记录");
  expect(errors).toEqual([]);
});

test("Document properties open inline below a single tag trigger without an editor margin bar", async ({ page, request }) => {
  const errors = watchErrors(page);

  const created: CreatedModule = await (await request.post(`${API}/modules`, {
    data: { title: `Inline Props ${stamp()}` },
  })).json();

  const characterRes = await request.post(`${API}/worlds/${created.module.world_id}/entities`, {
    data: {
      name: "方小满", doc_type: "character", attributes: { health: "40/40" },
      aliases: Array.from({ length: 15 }, (_, i) => `Another name ${String(i + 1)}`),
    },
  });

  expect(characterRes.ok()).toBe(true);
  const character: Entity = await characterRes.json();

  const seated = await request.patch(`${API}/entities/${character.id}`, {
    data: { meta: { seat: "player" } },
  });

  expect(seated.ok()).toBe(true);

  await page.goto(`/modules/${created.module.id}?doc=${character.id}`);
  const head = page.getByTestId("document-header");
  // No duplicate properties trigger in the header actions; only one unified trigger in the tag bar.
  await expect(head.getByTestId("editor-title-actions").getByRole("button", { name: /属性/ })).toHaveCount(0);
  const trigger = head.getByRole("button", { name: /属性/ });
  await expect(trigger).toHaveCount(1);
  await expect(trigger).toContainText("人物");
  await expect(trigger).toContainText("玩家");
  await expect(trigger).toContainText("属性");
  await expect(trigger).toContainText("1");
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("region", { name: "文档属性" })).toHaveCount(0);

  // Clicking the tag trigger expands properties directly below it instead of in a far-right drawer.
  await trigger.click();
  await expect(trigger).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("dialog", { name: "文档属性" })).toHaveCount(0);
  const panel = page.getByRole("region", { name: "文档属性" });
  await expect(panel).toBeVisible();

  const [triggerBox, panelBox, bodyBox] = await Promise.all([
    trigger.boundingBox(),
    panel.boundingBox(),
    page.getByRole("textbox", { name: "正文", exact: true }).boundingBox(),
  ]);

  expect(triggerBox).not.toBeNull();
  expect(panelBox).not.toBeNull();
  expect(bodyBox).not.toBeNull();
  expect(panelBox!.y).toBeGreaterThanOrEqual(triggerBox!.y + triggerBox!.height);
  expect(panelBox!.y - (triggerBox!.y + triggerBox!.height)).toBeLessThan(32);
  expect(Math.abs(panelBox!.x - triggerBox!.x)).toBeLessThan(24);
  expect(panelBox!.y + panelBox!.height).toBeLessThanOrEqual(bodyBox!.y);

  // Editing seat & attributes inside the inline panel persists and updates the tag pill.
  await panel.getByRole("combobox", { name: "入座" }).click();
  await page.getByRole("option", { name: "NPC", exact: true }).click();
  await expect(trigger).toContainText("NPC");
  const health = panel.getByRole("textbox", { name: "health的值", exact: true });
  await health.fill("35/40");
  await expect.poll(async () => (await readEntity(request, character.id)).attributes).toEqual({ health: "35/40" });

  await panel.getByRole("button", { name: "收起" }).press("Enter");
  await expect(trigger).toBeFocused();
  await trigger.press("Enter");
  await expect(panel).toBeVisible();

  // Clicking the trigger again collapses the inline panel.
  await trigger.click();
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  await expect(panel).toHaveCount(0);

  // Focusing the prose editor does not render the full-height vertical focus bar.
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await body.click();
  await expect(body).toBeFocused();

  const focusVisual = await page.evaluate(() => {
    const surface = document.querySelector("[data-testid='document-surface']");
    const content = document.querySelector("[data-testid='document-text']");
    const before = surface ? getComputedStyle(surface, "::before") : null;

    return {
      beforeContent: before?.content ?? null,
      beforeBorderLeft: before?.borderLeftWidth ?? null,
      outlineStyle: content ? getComputedStyle(content).outlineStyle : null,
    };
  });

  expect(focusVisual).toEqual({ beforeContent: "none", beforeBorderLeft: "0px", outlineStyle: "none" });

  // Rule documents also keep a single inline properties trigger in the tag bar.
  const system = `props_${stamp()}`;
  const rule: RuleRef = await (await request.put(`${API}/rules/${system}`, { data: { title: `Rule ${system}`, doc_types: [] } })).json();
  const ruleDoc: Entity = await (await request.post(`${API}/worlds/${rule.world_id}/entities`, { data: { name: "Core", doc_type: "text" } })).json();
  await page.goto(`/rules/${system}?doc=${ruleDoc.id}`);
  await expect(page.getByTestId("editor-title-actions").getByRole("button", { name: /属性/ })).toHaveCount(0);
  const ruleTrigger = page.getByTestId("document-header").getByRole("button", { name: /属性/ });
  await expect(ruleTrigger).toHaveCount(1);
  await ruleTrigger.click();
  await expect(page.getByRole("region", { name: "文档属性" })).toBeVisible();
  expect(errors).toEqual([]);
});

/** An RGB PNG whose top half is red and bottom half blue. */
function portraitPng(width: number, height: number): Buffer {
  const chunk = (kind: string, data: Buffer) => {
    const body = Buffer.concat([Buffer.from(kind, "latin1"), data]);
    const out = Buffer.alloc(data.length + 12);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(crc32(body), data.length + 8);

    return out;
  };

  const rows = Array.from({ length: height }, (_, y) => {
    const row = Buffer.alloc(width * 3 + 1);

    for (let x = 0; x < width; x++) row.set(y < height / 2 ? [200, 40, 40] : [40, 40, 200], x * 3 + 1);

    return row;
  });

  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.set([8, 2, 0, 0, 0], 8);

  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(Buffer.concat(rows))),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

const readMedia = async (request: APIRequestContext, id: string): Promise<MediaPayload> => await (await request.get(`${API}/media/${id}`)).json();

test("Every non-rule document carries a portrait header and link pickers show it", async ({ page, request }) => {
  const errors = watchErrors(page);
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name: `Portraits ${stamp()}` } })).json();

  const uploaded = await request.post(`${API}/worlds/${world.id}/media`, {
    multipart: { file: { name: "keeper.png", mimeType: "image/png", buffer: portraitPng(120, 120) }, role: "portrait", title: "Keeper" },
  });

  expect(uploaded.ok()).toBe(true);
  const portrait: MediaPayload = await uploaded.json();
  const face = `${API}/media/img/${portrait.key}/${String(portrait.image?.face)}.webp`;

  const keeper: Entity = await (await request.post(`${API}/worlds/${world.id}/entities`, {
    data: { name: "Keeper", doc_type: "character", avatar_ref: portrait.id },
  })).json();

  const logbook: Entity = await (await request.post(`${API}/worlds/${world.id}/entities`, {
    data: { name: "Logbook", doc_type: "text" },
  })).json();

  // A character renders the face rendition of its portrait in the document header.
  await page.goto(`/worlds/${world.id}?doc=${keeper.id}`);
  await expect(page.locator("[data-testid='editor-avatar-btn'] img")).toHaveAttribute("src", face);

  // A plain document outside a rule container offers the same portrait header.
  await page.goto(`/worlds/${world.id}?doc=${logbook.id}`);
  await expect(page.getByTestId("document-header").getByRole("button", { name: "设置头像" })).toBeVisible();

  // The link picker shows the face rendition of the document it links to.
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await body.click();
  await page.keyboard.type("[[Keeper");
  const menu = page.getByRole("listbox", { name: "链接词条" });
  const option = menu.getByRole("option").filter({ has: page.getByText("Keeper", { exact: true }) });
  await expect(option.locator("img[data-testid='document-menu-avatar']")).toBeVisible();
  await expect(option.locator("img[data-testid='document-menu-avatar']")).toHaveAttribute("src", face);
  await page.keyboard.press("Escape");
  expect(errors).toEqual([]);
});

test("Authors frame the face that small portraits show", async ({ page, request }) => {
  const errors = watchErrors(page);
  // Every document outside a rule container carries a portrait, so a plain entry frames one too.
  const { world, entity } = await proseEntry(request, "阿澈在码头长大。");

  const uploaded = await request.post(`${API}/worlds/${world.id}/media`, {
    multipart: { file: { name: "portrait.png", mimeType: "image/png", buffer: portraitPng(600, 800) }, role: "portrait", title: "阿澈" },
  });

  expect(uploaded.ok()).toBe(true);
  const asset: MediaPayload = await uploaded.json();
  const defaultFace = `${API}/media/img/${asset.key}/face-150-48-300.webp`;
  expect(asset.image).toEqual({ key: asset.key, width: 600, height: 800, face: "face-150-48-300" });
  expect((await request.patch(`${API}/entities/${entity.id}`, { data: { avatar_ref: asset.id } })).ok()).toBe(true);

  await page.goto(`/worlds/${world.id}?doc=${entity.id}`);
  const portrait = page.locator("[data-testid='editor-avatar-btn'] img");
  await expect(portrait).toHaveAttribute("src", defaultFace);
  await expect.poll(() => portrait.evaluate((img) => img instanceof HTMLImageElement ? img.naturalWidth : 0)).toBe(256);

  await page.getByRole("button", { name: "更换头像" }).click();
  const dialog = page.getByRole("dialog", { name: "选择头像" });
  const frame = dialog.getByRole("button", { name: "头像取景框" });
  const save = dialog.getByRole("button", { name: "保存取景" });
  await expect(save).toBeDisabled();

  // Drag the frame down with the pointer, then grow it from the keyboard.
  const bounds = await frame.boundingBox();
  expect(bounds).not.toBeNull();
  const start = { x: (bounds?.x ?? 0) + (bounds?.width ?? 0) / 2, y: (bounds?.y ?? 0) + (bounds?.height ?? 0) / 2 };
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  await page.mouse.move(start.x, start.y + 40, { steps: 5 });
  await page.mouse.up();
  await expect(save).toBeEnabled();
  await frame.focus();
  await frame.press("Shift+ArrowRight");
  await save.click();

  await expect.poll(async () => (await readMedia(request, asset.id)).focus).not.toBeNull();
  const framed = await readMedia(request, asset.id);
  expect(framed.focus?.x).toBe(150);
  expect(framed.focus?.y).toBeGreaterThan(48);
  expect(framed.focus?.s).toBe(312);
  const framedFace = `${API}/media/img/${asset.key}/face-150-${String(framed.focus?.y)}-312.webp`;
  expect(framed.image?.face).toBe(`face-150-${String(framed.focus?.y)}-312`);
  await expect(portrait).toHaveAttribute("src", framedFace);
  const served = await request.get(framedFace);
  expect(served.status()).toBe(200);
  expect(served.headers()["content-type"]).toBe("image/webp");
  await expect(save).toBeDisabled();

  await dialog.getByRole("button", { name: "恢复默认" }).click();
  await expect.poll(async () => (await readMedia(request, asset.id)).focus).toBeNull();
  await expect(portrait).toHaveAttribute("src", defaultFace);
  expect(errors).toEqual([]);
});
