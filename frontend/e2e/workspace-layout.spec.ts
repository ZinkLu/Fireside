import { expect, test, type Locator, type Page } from "@playwright/test";
import { API } from "./helpers";

interface RuleRef {
  world_id: string;
}

interface WorldRef {
  id: string;
}

interface ModuleRef {
  module: { world_id: string };
}

async function bounds(locator: Locator) {
  await expect(locator).toBeVisible();

  return (await locator.boundingBox())!;
}

async function workspaceLayout(page: Page, treeLabel: string) {
  const editor = page.getByRole("main", { name: "文档" });
  const files = await bounds(page.getByRole("complementary", { name: treeLabel }));
  const column = await bounds(editor);
  const body = await bounds(editor.getByRole("textbox", { name: "正文", exact: true }));
  const leftGutter = body.x - column.x;
  const rightGutter = column.x + column.width - body.x - body.width;
  expect(leftGutter).toBeGreaterThan(0);
  expect(rightGutter).toBeCloseTo(leftGutter, 0);

  return { files, column, bodyLeft: body.x, bodyWidth: body.width };
}

test("World, module and rule catalogs open the same document layout", async ({ page, request }) => {
  const system = `layout_${Date.now().toString(36)}`;
  const title = `Workspace ${system}`;

  const rule: RuleRef = await (await request.put(`${API}/rules/${system}`, { data: {
    title, doc_types: [{ key: "event", label: "Event" }],
  } })).json();

  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name: title, rules: system } })).json();
  const module: ModuleRef = await (await request.post(`${API}/modules`, { data: { title } })).json();

  const entries = [
    { catalog: "/worlds", label: "世界", container: world.id, docType: "event" },
    { catalog: "/modules", label: "模组", container: module.module.world_id, docType: "text" },
    { catalog: "/rules", label: "规则", container: rule.world_id, docType: "text" },
  ];

  await page.goto("/");
  await expect(page.getByRole("button", { name: "打开创作助手" })).toHaveCount(0);
  const layouts = [];

  for (const { catalog, label, container, docType } of entries) {
    const created = await request.post(`${API}/worlds/${container}/entities`, { data: { name: "Opening", doc_type: docType } });
    expect(created.ok()).toBe(true);
    await page.goto(catalog);
    await expect(page.getByRole("button", { name: "打开创作助手" })).toHaveCount(0);
    await page.getByRole("link").filter({ has: page.getByRole("heading", { name: title, exact: true }) }).click();
    await expect(page).toHaveTitle(`${title} · ${label} · Fireside`);

    if (label === "规则") {
      await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue("Opening");
    } else {
      if (label === "模组") await expect(page.getByRole("button", { name: "预览发布效果" })).toBeVisible();
      else await expect(page.getByRole("region", { name: "工作区扉页" })).toBeVisible();
      await page.getByRole("tree", { name: `${label}文件` }).getByRole("treeitem", { name: /Opening/ }).click();
    }

    const panel = page.getByRole("complementary", { name: "创作助手" });
    await expect(panel).toHaveCount(0);
    const closed = await workspaceLayout(page, `${label}文件`);
    const nav = await bounds(page.getByRole("navigation", { name: "主导航" }));
    const viewport = page.viewportSize()!;
    expect(closed.files.x).toBe(0);
    expect(closed.files.y).toBe(nav.y + nav.height);
    expect(closed.column.x).toBe(closed.files.width);
    expect(closed.column.x + closed.column.width).toBe(viewport.width);
    expect(closed.column.y + closed.column.height).toBe(viewport.height);

    await page.getByRole("button", { name: "打开创作助手" }).click();
    await expect.poll(async () => {
      const box = await bounds(panel);

      return box.x + box.width;
    }).toBeLessThanOrEqual(viewport.width);
    const aside = await bounds(panel);
    const opened = await workspaceLayout(page, `${label}文件`);
    expect(opened).toEqual(closed);
    expect(aside.x).toBeGreaterThanOrEqual(closed.files.width);
    expect(aside.x + aside.width).toBeGreaterThan(viewport.width - 32);
    await panel.getByRole("button", { name: "收起创作助手" }).click();
    await expect(panel).toHaveCount(0);
    expect(await workspaceLayout(page, `${label}文件`)).toEqual(closed);
    layouts.push({ closed, opened });

    await page.getByRole("link", { name: `返回${label}` }).click();
    await expect(page.getByRole("navigation", { name: "工坊资料库" })).toBeVisible();
    expect(new URL(page.url()).pathname).toBe(catalog);
  }

  expect(layouts[1]).toEqual(layouts[0]);
  expect(layouts[2]).toEqual(layouts[0]);
});
