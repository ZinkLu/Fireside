import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers";

test("Settings sections open and persist changes automatically", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/settings");
  const nav = page.getByRole("navigation", { name: "设置分区" });

  for (const [section, heading] of [["模型服务", "模型服务"], ["模型分配", "模型分配"], ["模型目录", "模型目录"], ["Agent", "运行引擎"], ["用量与花费", "用量与花费"], ["安全", "安全"], ["数据与维护", "数据与维护"], ["个人偏好", "个人偏好"]] as const) {
    await nav.getByRole("button", { name: new RegExp(`^${section}`) }).or(nav.getByRole("link", { name: new RegExp(`^${section}`) })).click();
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
  }

  await page.getByLabel("显示名称").fill("老周");
  await page.getByLabel("显示名称").blur();
  await expect(page.getByText("已保存").first()).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("显示名称")).toHaveValue("老周");
  await page.getByLabel("显示名称").fill("我");
  await page.getByLabel("显示名称").blur();
  await expect(page.getByText("已保存").first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("Agent templates show, validate, save and clear the absolute compaction trigger per role", async ({ page, request }) => {
  const errors = watchErrors(page);

  const saved = async (role: string) => {
    const templates: { role: string; harness: { compact_trigger_tokens?: number | null } }[] = await (await request.get("/api/v1/agent-templates")).json();

    return templates.find((template) => template.role === role)?.harness.compact_trigger_tokens ?? null;
  };

  const openContext = async (role: string) => {
    await page.getByRole("radiogroup", { name: "选择 Agent" }).getByRole("radio", { name: role, exact: true }).click();
    await page.getByRole("button", { name: "上下文处理（内置引擎）" }).click();

    return page.getByLabel("触发压缩的词元数");
  };

  await page.goto("/settings");
  await page.getByRole("navigation", { name: "设置分区" }).getByRole("button", { name: /^Agent/ }).or(page.getByRole("navigation", { name: "设置分区" }).getByRole("link", { name: /^Agent/ })).click();
  let trigger = await openContext("GM");
  await expect(trigger).toHaveValue("");

  await trigger.fill("999");
  await expect(page.getByText("请填写 1000–10000000 词元，或留空。")).toBeVisible();
  await trigger.fill("10000001");
  await expect(page.getByText("请填写 1000–10000000 词元，或留空。")).toBeVisible();
  await trigger.fill("64000");
  await expect(page.getByText("请填写 1000–10000000 词元，或留空。")).toHaveCount(0);
  await trigger.blur();
  await expect.poll(() => saved("gm")).toBe(64000);

  // Each role keeps its own trigger.
  trigger = await openContext("玩家");
  await expect(trigger).toHaveValue("");
  expect(await saved("player")).toBeNull();

  await page.reload();
  trigger = await openContext("GM");
  await expect(trigger).toHaveValue("64000");
  await trigger.fill("");
  await trigger.blur();
  await expect.poll(() => saved("gm")).toBeNull();
  await page.reload();
  trigger = await openContext("GM");
  await expect(trigger).toHaveValue("");
  expect(errors).toEqual([]);
});
