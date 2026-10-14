import { expect, test } from "@playwright/test";

test("settings deep links keep the selected section and its first action in view", async ({ page }) => {
  await page.goto("/settings?section=data");
  const navigation = page.getByRole("navigation", { name: "设置分区", exact: true });
  const current = navigation.getByRole("button", { name: /数据与维护/ });
  await expect(current).toHaveAttribute("aria-pressed", "true");
  await expect(current).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("button", { name: "检查数据状态" })).toBeInViewport({ ratio: 1 });

  await navigation.getByRole("button", { name: /个人偏好/ }).click();
  await expect(page).toHaveURL(/section=appearance/);
  await expect(page.getByLabel("显示名称")).toBeInViewport({ ratio: 1 });
  await expect(navigation.getByRole("button", { name: /个人偏好/ })).toHaveAttribute("aria-pressed", "true");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("nested cast navigation leaves the selected seat editable in the first screen", async ({ page, request, isMobile }) => {
  const response = await request.post("/api/v1/samples/gray-harbor/install?fresh=true");
  expect(response.status()).toBe(201);
  const { channel_id: channelId } = await response.json() as { channel_id: string };
  await page.goto(`/channels/${channelId}/settings?section=cast`);
  const sections = page.getByRole("navigation", { name: "剧本设置分区", exact: true });
  const members = page.getByRole("navigation", { name: "席位与 Agent 列表", exact: true });
  const cast = page.locator("#channel-settings-cast");
  await expect(sections.getByRole("button", { name: /^席位与 Agent/ })).toBeInViewport({ ratio: 1 });
  await expect(cast.getByRole("combobox", { name: "导演由谁扮演" })).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

  await members.getByRole("button", { name: /^方向助手/ }).click();
  await expect(cast.getByRole("heading", { name: "方向助手", exact: true })).toBeInViewport({ ratio: 1 });
  await page.reload();
  await expect(members.getByRole("button", { name: /^方向助手/ })).toHaveAttribute("aria-pressed", "true");
  if (isMobile) await expect(members.getByRole("button", { name: /^方向助手/ })).toBeInViewport({ ratio: 1 });

  await sections.getByRole("button", { name: /^推演/ }).click();
  await expect(page).toHaveURL(/section=rehearsal/);
  await expect(page.getByLabel("每次推演的默认轮数")).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
