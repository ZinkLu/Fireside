// D-059 / D-060 / D-063：Agent 悬浮球是快捷入口（目标页在导航里也有位置）；席位调用记录展示上下文构建与思考过程。
import { expect, test, type APIRequestContext } from "@playwright/test";

interface SampleIds { channel_id: string }
const API = "/api/v1";

async function sample(request: APIRequestContext): Promise<SampleIds> {
  const response = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  expect(response.status()).toBe(201);
  return response.json();
}

async function invokeTurn(request: APIRequestContext, channelId: string): Promise<string> {
  const seats = await (await request.get(`${API}/channels/${channelId}/seats`)).json() as { id: string; role: string }[];
  const seat = seats.find((s) => s.role === "character")!;
  const run = await request.post(`${API}/channels/${channelId}/agents/invoke`, { data: { seat_id: seat.id } });
  expect(run.status()).toBe(200);
  return (await run.json()).trace.id as string;
}

test("agent orb opens the assistant and channel agent entries from any page", async ({ page, request, isMobile }) => {
  const ids = await sample(request);
  await page.goto("/");
  const orb = page.getByRole("button", { name: "打开 Agent 菜单" });
  await expect(orb).toBeVisible();
  await orb.click();
  const menu = page.getByRole("navigation", { name: "Agent 菜单" });
  await expect(menu).toBeVisible();
  // 首页没有剧本上下文：只显示创作助手
  await expect(menu.getByRole("link")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(menu).not.toBeVisible();

  // 剧本桌面由侧栏承接，手机保留应用顶栏入口。
  await page.goto(`/channels/${ids.channel_id}`);
  if (isMobile) await page.getByRole("button", { name: "打开导航" }).click();
  else await expect(page.locator(".agent-orb-root")).toHaveCount(0);
  const sidebar = page.getByRole("navigation", { name: "剧本导航" });
  await sidebar.getByRole("link", { name: "调用记录" }).click();
  await expect(page.getByRole("heading", { name: "调用记录", level: 1 })).toBeVisible();
  if (isMobile) await page.getByRole("button", { name: "打开导航" }).click();
  await expect(sidebar.getByRole("link", { name: "调用记录" })).toHaveAttribute("aria-current", "page");
  await sidebar.getByRole("button", { name: "创作助手" }).click();
  await expect(page).toHaveURL(/\/assistant\?/);
  await expect(page.getByRole("main", { name: "创作助手对话页面" })).toBeVisible();

  // 旧的角色配置链接落到席位与 Agent / 调用记录
  await page.goto(`/channels/${ids.channel_id}/agents`);
  await expect(page).toHaveURL(new RegExp(`/channels/${ids.channel_id}/settings\\?section=cast$`));
  await page.goto(`/channels/${ids.channel_id}/agents?tab=traces`);
  await expect(page).toHaveURL(new RegExp(`/channels/${ids.channel_id}/traces$`));
});

test("seat tray opens the trace drawer with context sections and tool calls", async ({ page, request }) => {
  const ids = await sample(request);
  await invokeTurn(request, ids.channel_id);
  await page.goto(`/channels/${ids.channel_id}`);
  // 登场人物在可收起的上下文区里（可能默认收起，先展开）
  const toggle = page.getByRole("button", { name: "人物", exact: true });
  if (await toggle.getAttribute("aria-expanded") !== "true") await toggle.click();
  const seatCard = page.getByRole("button", { name: /张三|李四|周衡/ }).first();
  await seatCard.click();
  await page.getByRole("button", { name: "人物操作", exact: true }).click();
  const traces = page.getByRole("menuitem", { name: "调用记录", exact: true });
  await traces.click();
  const drawer = page.getByRole("dialog", { name: /本幕调用记录/ });
  await expect(drawer).toBeVisible();
  const detail = drawer.getByRole("button", { name: "查看过程", exact: true }).first();
  await expect(detail).toBeVisible();
  await detail.click();
  await expect(drawer.getByRole("heading", { name: "上下文构建" })).toBeVisible();
  await expect(drawer.getByRole("heading", { name: "工具调用" })).toBeVisible();
  await expect(drawer.getByRole("heading", { name: "思考过程" })).toBeVisible();
  await drawer.getByRole("button", { name: "收起", exact: true }).click();
  await expect(drawer).not.toBeVisible();
});

test("global agent template saves an agent loop choice as soon as it is picked", async ({ page, request }) => {
  const templatePut = () => page.waitForResponse((response) =>
    response.url().endsWith(`${API}/agent-templates/actor`) && response.request().method() === "PUT"
  );
  try {
    await page.goto("/settings?section=agents");
    const engine = page.getByRole("combobox", { name: /运行引擎/ });
    await expect(engine).toContainText("跟随全局配置");

    await engine.click();
    const saved = templatePut();
    await page.getByRole("option", { name: "pydantic-ai（内置）" }).click();
    expect((await saved).status()).toBe(200);
    await expect(engine).toContainText("pydantic-ai（内置）");
    await page.reload();
    await expect(engine).toContainText("pydantic-ai（内置）");

    await engine.click();
    const cleared = templatePut();
    await page.getByRole("option", { name: "跟随全局配置" }).click();
    expect((await cleared).status()).toBe(200);
    await expect(engine).toContainText("跟随全局配置");
  } finally {
    await request.put(`${API}/agent-templates/actor`, { data: { loop: "" } });
  }
});
