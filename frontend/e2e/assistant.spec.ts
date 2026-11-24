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
