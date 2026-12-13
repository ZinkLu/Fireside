import { expect, test } from "@playwright/test";
import { API, sampleVersion } from "./helpers";

interface WorldRef {
  id: string;
}

test("A narrow authoring window explains the required width @consumer", async ({ page, request }) => {
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name: `Narrow window ${Date.now().toString(36)}` } })).json();
  await page.goto(`/worlds/${world.id}`);
  await expect(page.getByRole("heading", { name: "请放宽窗口" })).toBeVisible();
  await expect(page.getByText("牌桌在手机上可以直接用。")).toBeVisible();
  const back = page.getByRole("link", { name: "返回世界列表" });
  await expect(back).toBeVisible();
  await expect(back).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(back).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(back).toBeFocused();
  await back.click();
  await page.waitForURL(/\/worlds$/);
  await expect(page.getByRole("heading", { name: "请放宽窗口" })).toHaveCount(0);
});

test("Rule documents and the sandbox work on a narrow screen @consumer", async ({ page, request }) => {
  await sampleVersion(request);
  await page.goto("/rules/dnd5e_srd");
  await expect(page.getByRole("tree", {name:"规则文件"})).toBeVisible();
  await page.getByRole("treeitem", {name: "Core Rules"}).click();
  const title = page.getByRole("textbox", { name: "标题" });
  await expect(title).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: "打开创作助手" }).click();
  const close = page.getByRole("button", { name: "收起创作助手" });
  await expect(close).toBeInViewport({ ratio: 1 });
  await close.focus();
  await page.keyboard.press("Shift+Tab");
  expect(await page.locator("[data-testid='workspace-main'] :focus, [data-testid='editor-files'] :focus").count()).toBe(0);
  await close.click();
  await expect(title).toHaveValue("Core Rules");
  await page.getByRole("button", {name:"规则试跑"}).click();
  const sandbox = page.getByRole("dialog", {name:"规则试跑"});
  await sandbox.getByLabel("算式").fill("result = 12");
  await sandbox.getByRole("button", {name:"试跑", exact:true}).click();
  await expect(sandbox.getByLabel("试跑结果")).toHaveText("12");
});
