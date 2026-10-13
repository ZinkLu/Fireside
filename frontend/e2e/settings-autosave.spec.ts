// AC-FE-SETTINGS：剧本设置的改动自动保存——越界值只提示不保存，开关立即保存，席位与 Agent 里的 Agent 档案停顿后保存，刷新后仍在。
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const API = "/api/v1";

async function sample(request: APIRequestContext): Promise<string> {
  const response = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  expect(response.status()).toBe(201);
  return ((await response.json()) as { channel_id: string }).channel_id;
}

const write = (page: Page, method: string, suffix: string) => page.waitForResponse((response) =>
  response.request().method() === method && response.url().endsWith(suffix)
);

test("rehearsal settings save themselves and reject out-of-range values", async ({ page, request }) => {
  const channelId = await sample(request);
  await page.goto(`/channels/${channelId}/settings?section=rehearsal`);
  const section = page.locator("#channel-settings-rehearsal");
  const rounds = section.getByLabel("每次推演的默认轮数");

  let sent = 0;
  page.on("request", (r) => { if (r.method() === "PUT" && r.url().endsWith(`/channels/${channelId}/settings`)) sent += 1; });
  await rounds.fill("25");
  await expect(section.getByText("请填写 1–20 的整数。")).toBeVisible();
  await page.waitForTimeout(1200);
  expect(sent).toBe(0);

  const saved = write(page, "PUT", `/channels/${channelId}/settings`);
  await rounds.fill("4");
  expect((await saved).status()).toBe(200);
  await expect(section.getByRole("status")).toHaveText("已保存");

  const toggled = write(page, "PUT", `/channels/${channelId}/settings`);
  await section.getByRole("switch", { name: /新内容自动配音/ }).click();
  expect((await toggled).status()).toBe(200);

  await page.reload();
  await expect(section.getByLabel("每次推演的默认轮数")).toHaveValue("4");
  await expect(section.getByRole("switch", { name: /新内容自动配音/ })).toHaveAttribute("aria-checked", "true");
});

test("mechanism details open in place and the cast keeps seats and agent profiles together", async ({ page, request }) => {
  const channelId = await sample(request);
  await page.goto(`/channels/${channelId}/settings?section=mode`);
  const mode = page.locator("#channel-settings-mode");
  const adjudication = mode.getByRole("switch", { name: /裁定/ });
  const on = (await adjudication.getAttribute("aria-checked")) === "true";
  const saved = write(page, "PUT", `/channels/${channelId}/permissions`);
  await adjudication.click();
  expect((await saved).status()).toBe(200);
  await expect(mode.getByLabel("裁定规则")).toBeVisible({ visible: !on });

  await page.goto(`/channels/${channelId}/settings?section=cast`);
  const cast = page.locator("#channel-settings-cast");
  const members = cast.getByRole("navigation", { name: "席位与 Agent 列表" });
  const member = members.getByRole("button", { name: /人物 · / }).first();
  const memberName = (await member.locator("strong").textContent()) ?? "";
  await member.click();
  await expect(cast.getByRole("combobox", { name: `${memberName}由谁扮演` })).toBeVisible();
  const profileSaved = write(page, "PUT", `/channels/${channelId}/agents`);
  await cast.getByLabel("世界观").fill("只信自己亲眼看到的东西。");
  expect((await profileSaved).status()).toBe(200);
  await expect(members.getByRole("button", { name: /已调整/ })).toBeVisible();

  await page.reload();
  await members.getByRole("button", { name: /已调整/ }).click();
  await expect(cast.getByLabel("世界观")).toHaveValue("只信自己亲眼看到的东西。");
});
