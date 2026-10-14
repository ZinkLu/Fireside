import { expect, test, type APIRequestContext } from "@playwright/test";
import type { Entity } from "@fireside/api-client";

const API = "/api/v1";
async function wiki(request: APIRequestContext) {
  const response = await request.post(`${API}/worlds`, { data: { name: "词条回归世界" } });
  expect(response.status()).toBe(201);
  const world = await response.json() as { id: string };
  const target = await (await request.post(`${API}/worlds/${world.id}/entities`, { data: { kind: "place", name: "北港", summary: "雾中的港口。" } })).json() as Entity;
  const character = await (await request.post(`${API}/worlds/${world.id}/entities`, { data: {
    kind: "character", name: "林舟", aliases: ["舟"], summary: `从[[北港]]归来。另见[港口档案](wiki:${target.id})。`,
    profile: { persona: "耐心而谨慎", voice: "言简意赅", motivation: "寻找失散的朋友", initial_beliefs: ["海雾会退去"], play_notes: "留意细节" },
  } })).json() as Entity;
  return { world, target, character };
}

test("Wiki edits stay in the article; explicit links navigate inside the same world", async ({ page, request, isMobile }) => {
  const { world, target, character } = await wiki(request);
  const errors: string[] = [];
  page.on("pageerror", (error) => { errors.push(error.message); });
  await page.goto(`/worlds/${world.id}?tab=entities&entity=${character.id}`);
  const article = page.locator(".entity-wiki-article");
  if (isMobile) {
    await expect(page.getByRole("combobox", { name: "当前档案", exact: true })).toContainText("林舟");
    await expect(page.getByRole("combobox", { name: "档案类型", exact: true })).toBeVisible();
  }
  await expect(article.getByRole("link", { name: "北港", exact: true })).toBeVisible();
  await article.getByRole("button", { name: "编辑档案", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await article.getByRole("textbox", { name: "简介", exact: true }).fill("常去[[北港|旧港]]。\n\n**随身物品**：记录簿。");
  await article.getByRole("textbox", { name: "性格与习惯", exact: true }).fill("遇事先确认细节。");
  await article.getByRole("button", { name: "保存档案", exact: true }).click();
  await expect(article.getByRole("textbox")).toHaveCount(0);
  await expect(article.getByText("遇事先确认细节。", { exact: true })).toBeVisible();
  await page.reload();
  await expect(article.getByText("遇事先确认细节。", { exact: true })).toBeVisible();
  await article.getByRole("button", { name: "编辑档案", exact: true }).click();
  await article.getByRole("textbox", { name: "名字", exact: true }).fill("不保存的名字");
  await article.getByRole("button", { name: "取消编辑", exact: true }).click();
  await expect(article.getByRole("heading", { name: "林舟", exact: true })).toBeVisible();
  await article.getByRole("link", { name: "旧港", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`entity=${target.id}`));
  await expect(article.getByRole("heading", { name: "北港", exact: true })).toBeVisible();
  if (isMobile) {
    const current = page.getByRole("combobox", { name: "当前档案", exact: true });
    await expect(current).toContainText("北港");
    await current.click();
    await page.getByRole("option", { name: /林舟/ }).click();
    await expect(page).toHaveURL(new RegExp(`entity=${character.id}`));
    await expect(article.getByRole("heading", { name: "林舟", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "新建档案", exact: true }).click();
    const create = page.getByRole("dialog", { name: "新建档案", exact: true });
    await create.getByRole("textbox", { name: "名字", exact: true }).fill("内海灯塔");
    await create.getByRole("textbox", { name: "简介", exact: true }).fill("为夜航船只指引方向。");
    await create.getByRole("button", { name: "AI 起草词条", exact: true }).click();
    await expect(create).toBeHidden();
    const assistant = page.getByRole("dialog", { name: "创作助手", exact: true });
    await expect(assistant).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(1);
    await expect(assistant.getByRole("textbox", { name: "向创作助手提问" })).toHaveValue(/内海灯塔[\s\S]*为夜航船只指引方向/);
  }
  expect(errors).toEqual([]);
});

test("Text selection offers creation next to the selection without covering the viewport edge", async ({ page, request }) => {
  const { world, character } = await wiki(request);
  await page.goto(`/worlds/${world.id}?tab=entities&entity=${character.id}`);
  const article = page.locator(".entity-wiki-article");
  await article.getByRole("button", { name: "编辑档案", exact: true }).click();
  const input = article.getByRole("textbox", { name: "简介", exact: true });
  await input.fill("内海灯塔矗立在远方。");
  await input.focus();
  await input.evaluate((node: HTMLTextAreaElement) => { node.setSelectionRange(0, 4); node.dispatchEvent(new KeyboardEvent("keyup", { key: "ArrowRight", bubbles: true })); });
  const create = page.getByRole("button", { name: "创建关联词条", exact: true });
  await expect(create).toBeVisible();
  const box = await create.boundingBox();
  const viewport = page.viewportSize();
  expect(box && viewport && box.x >= 0 && box.y >= 0 && box.x + box.width <= viewport.width && box.y + box.height <= viewport.height).toBeTruthy();
  await create.click();
  const drawer = page.getByRole("dialog", { name: "创作助手", exact: true });
  await expect(drawer).toBeVisible();
  await expect(drawer.getByRole("textbox", { name: "向创作助手提问" })).toHaveValue(/内海灯塔/);
  await expect(drawer.getByText(/已附带来源词条/)).toBeVisible();
});

test("Assistant stores and displays the session engine across reloads", async ({ page, request }) => {
  const { world } = await wiki(request);
  await page.goto(`/assistant?world=${world.id}`);
  await expect(page.getByRole("combobox", { name: "新会话运行引擎" })).toBeVisible();
  await expect(page.getByText("当前为离线测试模式，只返回固定示例，不能正常对话。", { exact: false })).toBeVisible();
  await page.getByRole("combobox", { name: "新会话运行引擎" }).click();
  await page.getByRole("option", { name: "pydantic-ai（内置）", exact: true }).click();
  await page.getByRole("combobox", { name: "新会话运行引擎" }).click();
  await page.getByRole("option", { name: /^默认 ·/ }).click();
  await page.getByRole("combobox", { name: "工作模式", exact: true }).click();
  await page.getByRole("option", { name: "只查询资料", exact: true }).click();
  await page.getByRole("textbox", { name: "向创作助手提问" }).fill("查阅林舟的档案。");
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect(page).toHaveURL(/session=aus_/);
  await expect(page.getByRole("log", { name: "创作助手会话" })).toHaveAttribute("aria-busy", "false");
  await expect(page.getByRole("textbox", { name: "向创作助手提问" })).toHaveValue("");
  await expect(page.locator(".authoring-message.is-assistant")).toBeVisible();
  const id = new URL(page.url()).searchParams.get("session");
  expect(id).toBeTruthy();
  const detail = await (await request.get(`${API}/authoring/sessions/${String(id)}`)).json() as { session: { loop: string } };
  expect(detail.session.loop).toBe("pydantic_ai");
  await page.reload();
  await expect(page.locator(".authoring-engine .agent-engine-badge")).toHaveText("Pydantic AI");
  await expect(page.getByText("本会话固定使用此引擎 · 新会话可更换")).toBeHidden();
  await page.getByRole("button", { name: "引擎详情", exact: true }).click();
  await expect(page.getByText("本会话固定使用此引擎 · 新会话可更换")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "新会话运行引擎" })).toHaveCount(0);
});
