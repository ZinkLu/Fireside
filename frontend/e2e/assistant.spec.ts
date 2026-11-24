import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers";

test("Authoring proposals change the document tree only after approval", async ({ page, request }) => {
  const errors = watchErrors(page);
  const world = await (await request.post("/api/v1/worlds", { data: { name: `Authoring ${Date.now().toString(36)}` } })).json() as { id: string };
  await page.goto(`/worlds/${world.id}`);
  await expect(page.getByRole("heading", { name: "还没有文档" })).toBeVisible();
  await page.getByRole("button", { name: "打开创作助手" }).click();
  await page.getByPlaceholder(/描述你想新建/).fill("Create a character document.");
  await page.getByRole("button", { name: "发送" }).click();
  const apply = page.getByRole("button", { name: /^采纳所选/ });
  await expect(apply).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("heading", { name: "还没有文档" })).toBeVisible();
  await apply.click();
  await expect(page.getByText("已采纳").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "还没有文档" })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("Assistant is hidden outside editor pages, overlays without squeezing, and follows the active document", async ({ page, request }) => {
  const errors = watchErrors(page);
  for (const route of ["/", "/worlds", "/modules", "/rules", "/settings"]) {
    await page.goto(route);
    await expect(page.getByRole("button", { name: "打开创作助手" })).toHaveCount(0);
  }
  await page.goto("/");
  await page.keyboard.press("Control+Shift+K");
  await expect(page.getByRole("complementary", { name: "创作助手" })).toHaveCount(0);

  const stamp = Date.now().toString(36);
  const world = await (await request.post("/api/v1/worlds", { data: { name: `Context ${stamp}` } })).json() as { id: string };
  expect((await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: "雾港码头", doc_type: "text" } })).ok()).toBe(true);
  expect((await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: "阿澈", doc_type: "character" } })).ok()).toBe(true);

  await page.goto(`/worlds/${world.id}`);
  const titleInput = page.getByRole("textbox", { name: "标题" });
  await expect(titleInput).toHaveValue(/雾港码头|阿澈/);
  const firstDoc = await titleInput.inputValue();
  const secondDoc = firstDoc === "雾港码头" ? "阿澈" : "雾港码头";

  const editorMain = page.getByRole("main", { name: "文档" });
  const body = editorMain.getByRole("textbox", { name: "正文", exact: true });
  await expect(body).toBeVisible();
  await body.focus();
  await page.keyboard.press("Control+Shift+k");
  await expect(page.getByRole("textbox", { name: "向创作助手提问" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(body).toBeFocused();
  const beforeMain = await editorMain.boundingBox();
  const beforeBody = await body.boundingBox();

  await page.getByRole("button", { name: "打开创作助手" }).click();
  const panel = page.getByRole("complementary", { name: "创作助手" });
  await expect(panel).toBeVisible();
  expect(await editorMain.boundingBox()).toEqual(beforeMain);
  expect(await body.boundingBox()).toEqual(beforeBody);

  await expect(panel.getByLabel("创作范围")).toHaveCount(0);
  await expect(panel.getByText(firstDoc, { exact: true }).first()).toBeVisible();
  await expect(panel.getByText("当前文档", { exact: true })).toBeVisible();

  await panel.getByPlaceholder(/描述你想新建/).fill("Expand the current document.");
  await panel.getByRole("button", { name: "发送" }).click();
  await expect(panel.getByText(`Review the proposed addition to ${firstDoc}.`)).toBeVisible({ timeout: 20_000 });
  await expect(panel.getByText(`· ${firstDoc}`)).toBeVisible();

  // Switching documents in the tree updates assistant context automatically while overlay stays open.
  await page.getByRole("tree", { name: "世界文件" }).getByRole("treeitem", { name: new RegExp(secondDoc) }).click();
  await expect(titleInput).toHaveValue(secondDoc);
  await expect(panel.getByLabel("当前工作区").getByText(secondDoc, { exact: true })).toBeVisible();

  await panel.getByPlaceholder(/描述你想新建/).fill("Expand this other document.");
  await panel.getByRole("button", { name: "发送" }).click();
  await expect(panel.getByText(`Review the proposed addition to ${secondDoc}.`)).toBeVisible({ timeout: 20_000 });
  await expect(panel.getByText(`· ${secondDoc}`)).toBeVisible();

  const row = page.getByRole("treeitem", { name: new RegExp(secondDoc) });
  await row.focus();
  await panel.getByRole("textbox", { name: "向创作助手提问" }).focus();
  await page.keyboard.press("Escape");
  await expect(row).toBeFocused();
  await page.keyboard.press("Control+Shift+k");
  await expect(panel).toBeVisible();
  await row.press("Escape");
  await expect(panel).toHaveCount(0);
  await expect(row).toBeFocused();
  expect(errors).toEqual([]);
});
