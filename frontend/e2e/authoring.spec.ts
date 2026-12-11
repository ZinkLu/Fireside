import { expect, test, type Page } from "@playwright/test";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { openGame, sampleVersion, watchErrors } from "./helpers";

const stamp = () => Date.now().toString(36);

interface WorldRef {
  id: string;
}

interface EntityRef {
  id: string;
}

interface EntityMarkdown {
  body_markdown: string;
}

interface LobbyRef {
  version: { module_id: string };
}

interface GameBook {
  entries: { id: string; name: string; body_markdown: string }[];
}

interface WorldSummary {
  id: string;
  name: string;
}

interface RulesModuleRef {
  module: { id: string; world_id: string; rules: string; front_page_id: string };
}

interface EquipmentEntity {
  attributes: { inventory?: string[] };
}

interface ModuleDocSummary {
  id: string;
  name: string;
  source?: { overridden: boolean };
}

async function openModuleMenu(page: Page, itemName: string) {
  await page.getByRole("button", { name: "模组操作" }).click();
  await page.getByRole("menuitem", { name: itemName }).click();
}

async function openProperties(page: Page) {
  const panel = page.getByRole("region", { name: "文档属性" });

  if (!(await panel.isVisible())) await page.getByTestId("document-header").getByRole("button", { name: /属性/ }).click();
  await expect(panel).toBeVisible();

  return panel;
}

async function closeProperties(page: Page) {
  const panel = page.getByRole("region", { name: "文档属性" });

  if (await panel.isVisible()) await panel.getByRole("button", { name: "收起" }).click();
  await expect(panel).toHaveCount(0);
}

async function selectDocType(page: Page, label: string) {
  const drawer = await openProperties(page);
  await drawer.getByRole("combobox", { name: "类型", exact: true }).click();
  await page.getByRole("option", { name: label, exact: true }).click();
}

test("Create a world, link a character, freeze a module and start a game", async ({ page }) => {
  const errors = watchErrors(page);
  const worldName = `雾港${stamp()}`;
  await page.goto("/worlds");
  await page.getByRole("button", { name: "新建世界" }).first().click();
  await page.getByLabel("世界名称").fill(worldName);
  await page.getByRole("button", { name: "创建世界" }).click();
  await page.waitForURL(/\/worlds\/wld_/);

  await page.getByRole("button", { name: "新建文档" }).first().click();
  await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue(/^Untitled/);
  await page.keyboard.press("Escape");
  await page.getByRole("textbox", { name: "标题" }).fill("雾港码头");
  await expect(page.getByTestId("document-header").getByRole("button", { name: /^正文\s*属性/ })).toBeVisible();
  const body = page.getByTestId("document-text").first();
  await body.click();
  await page.keyboard.press("Control+End");
  await page.keyboard.type("码头的灯在雾里只亮半边。");
  await page.keyboard.press("Enter");
  await page.keyboard.type("阿澈");
  await expect(page.getByRole("status").filter({ hasText: "已保存" })).toBeVisible();

  await body.press("Shift+Home");
  const toolbar = page.getByRole("toolbar", { name: "选区操作" });
  await toolbar.getByRole("button", { name: "问助手" }).click();
  await expect(page.getByText("所选文字：阿澈")).toBeVisible();
  await page.getByRole("button", { name: "收起创作助手" }).click();
  await body.press("Control+End");
  await body.press("Shift+Home");
  await toolbar.getByRole("button", { name: "新建词条并链接" }).click();
  await toolbar.getByRole("radio", { name: "人物", exact: true }).click();
  await toolbar.getByRole("button", { name: "建立并链接" }).click();
  await expect(body.getByRole("link", { name: "阿澈" })).toBeVisible();
  await page.getByRole("tree", { name: "世界文件" }).getByRole("treeitem", { name: /阿澈/ }).click();
  await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue("阿澈");
  await page.getByTestId("document-text").first().click();
  await page.keyboard.type("要找到失踪的兄长。");
  await expect(page.getByRole("status").filter({ hasText: "已保存" })).toBeVisible();

  await page.getByRole("button", { name: "世界操作" }).click();
  await page.getByRole("menuitem", { name: "基于这个世界新建模组" }).click();
  await page.waitForURL(/\/modules\?new=1/);
  await page.getByLabel("模组标题").fill(`${worldName}的夜`);
  await page.getByRole("button", { name: "创建模组" }).click();
  await page.waitForURL(/\/modules\/mod_/);

  await page.getByRole("button", { name: "新建文档" }).first().click();
  await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue(/^Untitled/);
  await page.keyboard.press("Escape");
  await page.getByRole("textbox", { name: "标题" }).fill("灯灭之前");
  await expect(page.getByTestId("document-header").getByRole("button", { name: /^正文\s*属性/ })).toBeVisible();
  await page.getByTestId("document-text").first().click();
  await page.keyboard.type("最后一班渡船还没靠岸。");
  await expect(page.getByRole("status").filter({ hasText: "已保存" })).toBeVisible();

  await expect(page.getByRole("tree", { name: "模组文件" }).getByRole("treeitem", {name: /阿澈/})).toHaveCount(0);
  await openModuleMenu(page, "引用世界资料…");
  const resources = page.getByRole("dialog", {name: "引用世界资料"});
  await resources.getByRole("button", {name: /阿澈/}).click();
  await resources.getByRole("button", {name: "引用到模组"}).click();
  await expect(page.getByRole("textbox", {name: "标题"})).toHaveValue("阿澈");
  const drawer = await openProperties(page);
  await drawer.getByRole("combobox", { name: "入座" }).click();
  await page.getByRole("option", { name: "玩家", exact: true }).click();
  await closeProperties(page);
  await expect(page.getByRole("status").filter({ hasText: "已保存" })).toBeVisible();

  await openModuleMenu(page, "版本与开局…");
  await page.getByLabel("版本说明（选填）").fill("第一版");
  await page.getByRole("button", { name: "保存新版本" }).click();
  await page.getByRole("link", { name: "开一局" }).first().click();
  await page.waitForURL(/\/play\/new\//);
  await page.getByRole("link", { name: "选择角色", exact: true }).click();
  await expect(page.getByRole("heading", { name: `${worldName}的夜` })).toBeVisible();
  await page.getByRole("button", { name: "开始这一局" }).click();
  await page.waitForURL(/\/play\/gam_/);
  const feed = page.getByRole("region", { name: "这一局的记录" });
  await expect(feed.locator("[data-testid='narration'] p").first()).toHaveText(/\S+/, { timeout: 20_000 });
  await expect(feed.getByText("最后一班渡船还没靠岸。", { exact: true })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("Preview Markdown imports before adding them to the tree", async ({ page, request }) => {
  const errors = watchErrors(page);
  const world: WorldRef = await (await request.post("/api/v1/worlds", { data: { name: `Import ${stamp()}` } })).json();
  await page.goto(`/worlds/${world.id}`);
  await page.getByRole("button", { name: "世界操作" }).click();
  await page.getByRole("menuitem", { name: "导入 Markdown…" }).click();
  const file = join(mkdtempSync(join(tmpdir(), "fireside-md-")), "灯塔.md");
  writeFileSync(file, "灯塔守着港口。\n");
  await page.locator("[data-testid='markdown-import'] input[type=file]").setInputFiles(file);
  await expect(page.getByRole("list").getByText("灯塔", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "导入", exact: true }).click();
  await expect(page.getByRole("status").getByText("已新建 1 个词条")).toBeVisible();
  await page.getByRole("button", { name: "完成" }).click();
  await expect(page.getByRole("tree", { name: "世界文件" }).getByRole("treeitem", { name: /灯塔/ })).toBeVisible();
  expect(errors).toEqual([]);
});

test("Export and import a playable module", async ({ page, request }) => {
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);
  const lobby: LobbyRef = await (await request.get(`/api/v1/module-versions/${versionId}/lobby`)).json();
  await page.goto(`/modules/${lobby.version.module_id}`);
  await openModuleMenu(page, "版本与开局…");

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "导出模组包" }).first().click(),
  ]);

  const zip = join(mkdtempSync(join(tmpdir(), "fireside-pkg-")), "package.zip");
  await download.saveAs(zip);

  await page.goto("/modules");
  await page.getByRole("button", { name: "导入模组包" }).click();
  await page.locator("input[type=file]").setInputFiles(zip);
  await page.getByRole("button", { name: "导入为新模组" }).click();
  await page.waitForURL(/\/modules\/mod_/);
  await openModuleMenu(page, "版本与开局…");
  await page.getByRole("link", { name: "开一局" }).first().click();
  await page.waitForURL(/\/play\/new\//);
  await page.getByRole("link", { name: "选择角色", exact: true }).click();
  expect(page.url()).not.toContain(versionId);
  await page.getByRole("button", { name: "开始这一局" }).click();
  await page.waitForURL(/\/play\/gam_/);
  await expect(page.getByRole("region", { name: "这一局的记录" }).locator("[data-testid='narration'] p").first()).toHaveText(/\S+/);
  expect(errors).toEqual([]);
});

test("Existing games keep their frozen documents", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  const url = await openGame(page, versionId, { GM: "me" });
  const gameId = new URL(url).pathname.split("/").at(-1)!;

  const lobby: LobbyRef = await (await request.get(`/api/v1/module-versions/${versionId}/lobby`)).json();
  const book = async (): Promise<GameBook> => await (await request.get(`/api/v1/games/${gameId}/book`)).json();

  const frozen = (await book()).entries.find(entry => entry.name === "方小满")!;
  await page.goto(`/modules/${lobby.version.module_id}?doc=${frozen.id}`);
  await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue(frozen.name);
  const body = page.getByRole("textbox", { name: "正文", exact: true });
  await body.click();
  await body.press("Control+End");
  const edit = `（修订${stamp()}）`;
  await page.keyboard.type(edit);
  await expect.poll(async () => {
    const draft: EntityMarkdown = await (await request.get(`/api/v1/entities/${frozen.id}`)).json();

    return draft.body_markdown;
  }).toContain(edit);

  await page.goto(url);
  expect((await book()).entries.find(entry => entry.id === frozen.id)?.body_markdown).toBe(frozen.body_markdown);
});

test("Sample rules supply document types, attributes and a working calculator", async ({ page, request }) => {
  const errors = watchErrors(page);
  const bulkReads: string[] = [];
  page.on("request", req => {
    if (req.method() === "GET" && /\/worlds\/[^/]+\/entities$/.test(new URL(req.url()).pathname)) bulkReads.push(req.url());
  });
  await sampleVersion(request);

  await page.goto("/rules");
  await expect(page.getByRole("link", { name: /D&D SRD/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /赛博朋克 RED/ })).toHaveCount(0);
  await page.getByRole("link", { name: /D&D SRD/ }).click();
  await page.waitForURL(/\/rules\/dnd5e_srd(\?|$)/);
  await expect(page.getByRole("tree", { name: "规则文件" })).toBeVisible();
  await page.getByRole("treeitem", {name: "Core Rules"}).click();
  await expect(page.getByRole("textbox", {name: "标题"})).toHaveValue("Core Rules");
  await page.locator('[data-document-target="D20 Tests"]').first().click({modifiers: ["ControlOrMeta"]});
  await expect(page.getByRole("textbox", {name: "标题"})).toHaveValue("D20 Tests");
  await page.getByRole("button", { name: "规则试跑" }).click();
  const sandbox = page.getByRole("dialog", { name: "规则试跑" });
  await sandbox.getByRole("combobox", { name: "样本来源" }).click();
  await page.getByRole("option", {name: "D&D SRD 5.2.1 公共资料", exact: true}).click();
  await sandbox.getByRole("combobox", { name: "样本文档" }).click();
  await page.getByRole("option", {name: "Aboleth", exact: true}).click();
  await sandbox.getByLabel("算式").fill("docs['Aboleth']['hp'] - 4");
  expect(bulkReads).toEqual([]);
  await sandbox.getByRole("button", { name: "试跑", exact: true }).click();
  await expect(sandbox.getByLabel("试跑结果")).toHaveText("146");

  await page.goto("/modules?new=1");
  await page.getByLabel("模组标题").fill(`雪原剑影${stamp()}`);
  await page.getByRole("combobox", { name: "采用规则" }).click();
  await page.getByRole("option", { name: "D&D SRD 5.2.1", exact: true }).click();
  await page.getByRole("button", { name: "创建模组" }).click();
  await page.waitForURL(/\/modules\/mod_/);

  await page.getByRole("button", { name: "新建文档" }).first().click();
  await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue("Untitled");
  await page.keyboard.press("Escape");
  await page.getByRole("textbox", { name: "标题" }).fill("霜月长剑");
  await selectDocType(page, "武器");
  await page.getByRole("textbox", { name: "伤害骰" }).fill("1d8");
  await page.getByRole("textbox", { name: "射程" }).fill("5尺");
  await closeProperties(page);
  await expect(page.getByRole("status").filter({ hasText: "已保存" })).toBeVisible();
  await expect(page.getByRole("tree", { name: "模组文件" }).getByRole("treeitem", { name: /霜月长剑/ })).toBeVisible();

  await page.getByRole("button", { name: "新建文档" }).first().click();
  await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue("Untitled");
  await page.keyboard.press("Escape");
  await page.getByRole("textbox", { name: "标题" }).fill("林渊");
  await selectDocType(page, "人物");
  await page.getByRole("textbox", { name: "生命", exact: true }).fill("12");
  await page.getByRole("textbox", { name: "生命值上限" }).fill("12");
  const saves = page.getByRole("textbox", {name: "豁免调整值"});
  await saves.fill('{"dex":');
  await expect(saves).toHaveAttribute("aria-invalid", "true");
  await saves.fill('{"dex":3}');
  await expect(saves).toHaveAttribute("aria-invalid", "false");
  await page.getByRole("textbox", { name: "力量" }).fill("16");
  await page.getByRole("textbox", { name: "敏捷" }).fill("14");
  await closeProperties(page);
  const body = page.getByTestId("document-text").first();
  await body.click();
  await page.keyboard.press("Control+End");
  await page.keyboard.type("随身携带 [[霜月长剑]]。");
  await expect(page.getByRole("status").filter({ hasText: "已保存" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("Reference a public spell from Markdown and equipment from a character sheet", async ({page, request}) => {
  const errors = watchErrors(page);
  await sampleVersion(request);
  const worlds: WorldSummary[] = await (await request.get("/api/v1/worlds")).json();
  const library = worlds.find(w => w.name.includes("SRD"))!;
  const module: RulesModuleRef = await (await request.post("/api/v1/modules", {data: {title: "Overlay " + stamp(), source_world_id: library.id}})).json();
  expect(module.module.rules).toBe("dnd5e_srd");
  const path = `/api/v1/worlds/${module.module.world_id}/entities`;
  const player: EntityRef = await (await request.post(path, {data: {name: "Ada", doc_type: "character"}})).json();
  await page.goto(`/modules/${module.module.id}?doc=${player.id}`);
  const body = page.getByRole("textbox", {name: "正文", exact: true});
  await body.click();
  await page.keyboard.type("[[Shield");
  const menu = page.getByRole("listbox", {name:"链接词条"});
  await menu.getByRole("option").filter({has: page.getByText("Shield", {exact: true})}).click();
  await expect(body.getByRole("link", {name: "Shield", exact: true})).toBeVisible();
  const drawer = await openProperties(page);
  await drawer.getByRole("button", {name:"引用随身装备"}).click();
  const picker = page.getByRole("dialog", {name:"引用随身装备"});
  await picker.getByRole("textbox", {name:"查找文档"}).or(picker.getByRole("searchbox", {name:"查找文档"})).fill("治疗药水");
  await picker.getByRole("button", {name: /Potion of Healing/}).click();
  await expect.poll(async () => {
    const current: EquipmentEntity = await (await request.get(`/api/v1/entities/${player.id}`)).json();

    return current.attributes.inventory;
  }).toEqual(["[[Potion of Healing]]"]);
  const docs: ModuleDocSummary[] = await (await request.get(path)).json();
  expect(docs.flatMap(doc => doc.id === module.module.front_page_id ? [] : [doc.name]).sort()).toEqual(["Ada", "Potion of Healing", "Shield"]);
  expect(docs.find(d => d.name === "Shield")?.source?.overridden).toBe(false);
  expect(errors).toEqual([]);
});
