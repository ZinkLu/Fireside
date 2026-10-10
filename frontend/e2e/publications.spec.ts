import { expect, test } from "@playwright/test";

const API = "/api/v1";

test("publish an immutable version, use it independently, then withdraw future use", async ({ page, request }, testInfo) => {
  const installed = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  expect(installed.status()).toBe(201);
  const ids = await installed.json() as { world_id: string; channel_id: string; act_id: string; branch_id: string };
  await page.goto(`/channels/${ids.channel_id}?branch=${ids.branch_id}`);
  await page.getByRole("button", { name: /^继续推演/ }).click();
  await expect(page.getByRole("button", { name: "查看总结", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "这一幕定稿", exact: true }).click();
  await expect(page.getByRole("button", { name: "写下一幕", exact: true })).toBeVisible();
  await page.goto(`/channels/${ids.channel_id}/export`);
  await page.getByRole("button", { name: "保存作品版本", exact: true }).click();
  await page.getByRole("textbox", { name: "作品名称", exact: true }).fill("浏览器固定作品");
  await page.getByRole("button", { name: "发布固定版本", exact: true }).click();
  await expect(page).toHaveURL(/\/work-versions\/wvr_/);
  const versionPath = new URL(page.url()).pathname;
  const version = await (await request.get(`${API}${versionPath}`)).json() as { work: { id: string }; reading: { content: string }; version: { number: number } };
  expect(version.version.number).toBe(1);
  expect(version.reading.content.length).toBeGreaterThan(20);
  await expect(page.getByRole("heading", { name: "公开正文", exact: true })).toBeVisible();
  if (process.env.FIRESIDE_VISUAL_CONFIRM === "1") await page.screenshot({ path: testInfo.outputPath("publication.png"), fullPage: true });
  await page.reload();
  await expect(page.getByRole("heading", { name: "浏览器固定作品", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "取用并新建剧本", exact: true }).click();
  await expect(page).toHaveURL(/\/channels\/chn_/);
  expect(new URL(page.url()).pathname).not.toContain(ids.channel_id);
  const newChannelId = new URL(page.url()).pathname.split("/").at(-1)!;
  const newScreen = await (await request.get(`${API}/channels/${newChannelId}/screen`)).json() as { acts: { act: { status: string } }[] };
  expect(newScreen.acts.map(act => act.act.status)).toEqual(["committed", "draft"]);
  // 移动端「方向与工具」折叠区默认收起（DriverTray < 1200px），先展开再进方向编辑
  const toolsToggle = page.getByRole("button", { name: /^方向与工具/ });
  await toolsToggle.waitFor();
  if ((await toolsToggle.getAttribute("aria-expanded")) !== "true") {
    await toolsToggle.click();
  }
  await page.getByRole("button", { name: /^调整方向与在场角色/ }).click();
  await page.getByRole("textbox", { name: "本幕方向", exact: true }).fill("三人核对信件，确定下一幕要走的路线。");
  await page.getByRole("button", { name: "保存方向", exact: true }).click();
  await expect(page.getByRole("button", { name: /^继续推演/ })).toBeEnabled();
  await page.getByRole("button", { name: /^继续推演/ }).click();
  await expect(page.getByRole("button", { name: "查看总结", exact: true })).toBeVisible();

  await request.post(`${API}/worlds/${ids.world_id}/facts`, { data: { statement: "后续修改不应改变已发布正文" } });
  const reread = await (await request.get(`${API}${versionPath}`)).json() as { reading: { content: string } };
  expect(reread.reading.content).toBe(version.reading.content);
  await page.goto(versionPath);
  await page.getByRole("button", { name: "撤回版本", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "撤回版本", exact: true }).click();
  await expect(page.getByRole("button", { name: "取用并新建剧本", exact: true })).toBeDisabled();
  await expect(page.getByRole("heading", { name: "公开正文", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "全部版本", exact: true }).click();
  await expect(page.getByRole("link", { name: "版本 1", exact: true })).toBeVisible();
  expect((await request.get(`${API}/channels/${newChannelId}`)).ok()).toBeTruthy();
});
