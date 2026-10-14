import { expect, test, type APIRequestContext } from "@playwright/test";
import { DEFAULT_THEME } from "../packages/theme/src/index";

interface SampleIds { world_id: string; channel_id: string; branch_id: string; act_id: string }
interface Seat { id: string; role: string; entity_id: string }
interface Entity { id: string; kind: string; name: string }
interface Fact { id: string; statement: string; layer: string }
interface Screen { channel_id: string; acts: { act: { id: string; status: string }; events: { id: string; content: unknown }[] }[] }
const API = "/api/v1";

async function sample(request: APIRequestContext): Promise<SampleIds> {
  const response = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  expect(response.status()).toBe(201);
  return response.json();
}

test("author creates, adopts, commits, branches, compares and exports through the browser", async ({ page, request }) => {
  const ids = await sample(request);
  const errors: string[] = [];
  page.on("pageerror", (error) => { errors.push(error.message); });
  await page.goto(`/channels/${ids.channel_id}?branch=${ids.branch_id}`);
  await expect(page.getByRole("button", { name: /^继续推演/ })).toBeEnabled();
  await page.getByRole("button", { name: /^继续推演/ }).click();
  await expect(page.locator(".stage-dock .button-primary").filter({ hasText: "这一幕定稿" })).toBeEnabled();
  if (page.viewportSize()!.width <= 760) await page.getByRole("button", { name: "本幕工具", exact: true }).click();
  await page.getByRole("button", { name: "查看总结", exact: true }).click();
  const summary = page.getByRole("dialog", { name: /总结/ });
  await expect(summary).toBeVisible();
  const adopt = summary.getByRole("button", { name: "加入世界设定", exact: true });
  await expect(adopt.first()).toBeVisible();
  await adopt.first().click();
  await expect(summary.getByText(/（已采纳）/).first()).toBeVisible();
  await summary.getByRole("button", { name: "这一幕定稿", exact: true }).click();
  await expect(summary).not.toBeVisible();
  await page.goto(`/channels/${ids.channel_id}/lines`);
  await page.getByRole("button", { name: "分出新故事线", exact: true }).first().click();
  await expect(page).toHaveURL(new RegExp(`/channels/${ids.channel_id}\\?branch=`));
  const branch = new URL(page.url()).searchParams.get("branch");
  expect(branch).not.toBe(ids.branch_id);
  await page.getByRole("textbox", { name: "写下一幕的方向", exact: true }).focus();
  await page.getByRole("textbox", { name: "本幕方向" }).fill("周衡主动交出信件，张三核对港口封锁的时间，李四寻找其中的矛盾。");
  await page.getByRole("button", { name: "开幕", exact: true }).click();
  await page.getByRole("button", { name: /^继续推演/ }).click();
  await expect(page.locator(".stage-dock .button-primary").filter({ hasText: "这一幕定稿" })).toBeEnabled();
  await page.getByRole("button", { name: "这一幕定稿", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "写下一幕的方向", exact: true })).toBeVisible();
  await page.goto(`/channels/${ids.channel_id}/compare?a=${ids.branch_id}&b=${branch}`);
  await expect(page.getByRole("heading", { name: "当前设定差异" })).toBeVisible();
  const comparison = await request.get(`${API}/channels/${ids.channel_id}/compare?a=${ids.branch_id}&b=${branch}`);
  expect(comparison.headers()["x-llm-calls"]).toBe("0");
  await page.goto(`/channels/${ids.channel_id}/export`);
  await page.getByRole("button", { name: "生成 Markdown", exact: true }).click();
  await expect(page.getByRole("heading", { name: "导出完成", exact: true })).toBeVisible();
  const download = page.getByRole("link", { name: "下载文件", exact: true });
  const response = await request.get((await download.getAttribute("href"))!);
  expect(response.ok()).toBeTruthy();
  expect(await response.text()).toContain("灰港");
  await page.reload();
  await expect(page.getByRole("heading", { name: "导出完成", exact: true })).toBeVisible();

  // Reuse the same edited world and performed story for the module round trip.
  const originalTimeline = await (await request.get(`${API}/channels/${ids.channel_id}/timeline`)).json();
  const originalScreen = await (await request.get(`${API}/channels/${ids.channel_id}/screen?branch=${branch}`)).json() as Screen;
  expect(originalScreen.acts.flatMap((act) => act.events).length).toBeGreaterThan(0);
  const sourceCharacters = await (await request.get(`${API}/worlds/${ids.world_id}/entities?kind=character`)).json() as Entity[];
  const sourceFacts = await (await request.get(`${API}/worlds/${ids.world_id}/facts?layer=world&effective=true`)).json() as Fact[];
  expect(sourceCharacters.length).toBeGreaterThan(0);
  expect(sourceFacts.length).toBeGreaterThan(0);
  await page.goto(`/worlds/${ids.world_id}/export`);
  await page.getByRole("combobox", { name: "导出格式", exact: true }).click();
  await page.getByRole("option", { name: "JSON · 结构化数据", exact: true }).click();
  await page.getByRole("button", { name: "生成 JSON", exact: true }).click();
  await expect(page.getByRole("heading", { name: "导出完成", exact: true })).toBeVisible();
  const moduleDownload = await page.getByRole("link", { name: "下载文件", exact: true }).getAttribute("href");
  const moduleResponse = await request.get(moduleDownload!);
  expect(moduleResponse.ok()).toBeTruthy();
  const moduleBuffer = await moduleResponse.body();
  const module = JSON.parse(moduleBuffer.toString()) as { kind: string; entities: Entity[]; facts: Fact[]; events?: unknown[]; script?: unknown };
  expect(module.kind).toBe("module");
  expect(module.events ?? []).toEqual([]);
  expect(module.script).toBeUndefined();
  expect(module.entities.filter((entity) => entity.kind === "character").map((entity) => entity.name).sort()).toEqual(sourceCharacters.map((entity) => entity.name).sort());
  expect(module.facts.map((fact) => fact.statement).sort()).toEqual(sourceFacts.map((fact) => fact.statement).sort());
  await page.goto("/import");
  await page.locator('input[type="file"]').setInputFiles({ name: "gray-harbor-module.json", mimeType: "application/json", buffer: moduleBuffer });
  await page.getByRole("button", { name: "载入世界模组", exact: true }).click();
  await expect(page.getByRole("link", { name: "新建剧本", exact: true })).toBeVisible();
  const importedJobId = new URL(page.url()).searchParams.get("job");
  const importedJob = await (await request.get(`${API}/imports/${importedJobId}`)).json() as { status: string; world_id: string; channel_id?: string | null };
  expect(importedJob.status).toBe("done");
  expect(importedJob.world_id).not.toBe(ids.world_id);
  expect(importedJob.channel_id ?? null).toBeNull();
  const importedCharacters = await (await request.get(`${API}/worlds/${importedJob.world_id}/entities?kind=character`)).json() as Entity[];
  const importedFacts = await (await request.get(`${API}/worlds/${importedJob.world_id}/facts?layer=world&effective=true`)).json() as Fact[];
  expect(importedCharacters.map((entity) => entity.name).sort()).toEqual(sourceCharacters.map((entity) => entity.name).sort());
  expect(importedFacts.map((fact) => fact.statement).sort()).toEqual(sourceFacts.map((fact) => fact.statement).sort());
  const sourceEntityIds = new Set(sourceCharacters.map((entity) => entity.id));
  const sourceFactIds = new Set(sourceFacts.map((fact) => fact.id));
  expect(importedCharacters.every((entity) => !sourceEntityIds.has(entity.id))).toBeTruthy();
  expect(importedFacts.every((fact) => !sourceFactIds.has(fact.id))).toBeTruthy();
  const channels = await (await request.get(`${API}/channels`)).json() as { id: string; world_id: string }[];
  expect(channels.filter((channel) => channel.world_id === importedJob.world_id)).toEqual([]);
  await page.getByRole("link", { name: "新建剧本", exact: true }).click();
  const wizard = page.getByRole("dialog", { name: "新建剧本", exact: true });
  await wizard.getByRole("button", { name: "下一步" }).click();
  await wizard.getByRole("button", { name: "下一步" }).click();
  await wizard.getByRole("textbox", { name: "剧本名", exact: true }).fill("模组载入后的新剧本");
  for (const character of importedCharacters) await wizard.getByRole("checkbox", { name: character.name, exact: true }).click();
  await wizard.getByRole("button", { name: "创建剧本" }).click();
  await expect(wizard).not.toBeVisible();
  await expect(page.getByRole("textbox", { name: "本幕方向", exact: true })).toBeVisible();
  const newChannelId = new URL(page.url()).pathname.split("/").at(-1)!;
  expect(newChannelId).not.toBe(ids.channel_id);
  const beforeOpen = await (await request.get(`${API}/channels/${newChannelId}/screen`)).json() as Screen;
  expect(beforeOpen.acts).toEqual([]);
  await page.getByRole("textbox", { name: "本幕方向", exact: true }).fill("在导入世界中重新调查信件与港口封锁的关系。");
  await page.getByRole("button", { name: "开幕", exact: true }).click();
  await expect(page.getByRole("button", { name: /^继续推演/ })).toBeEnabled();
  const newScreen = await (await request.get(`${API}/channels/${newChannelId}/screen`)).json() as Screen;
  expect(newScreen.acts).toHaveLength(1);
  expect(newScreen.acts[0].act.status).toBe("draft");
  expect(newScreen.acts[0].events).toEqual([]);
  const newSeats = await (await request.get(`${API}/channels/${newChannelId}/seats`)).json() as Seat[];
  expect(newSeats.filter((seat) => seat.role === "character").map((seat) => seat.entity_id).sort()).toEqual(importedCharacters.map((entity) => entity.id).sort());
  expect(await (await request.get(`${API}/channels/${ids.channel_id}/timeline`)).json()).toEqual(originalTimeline);
  expect(await (await request.get(`${API}/channels/${ids.channel_id}/screen?branch=${branch}`)).json()).toEqual(originalScreen);
  expect(errors).toEqual([]);
});

test("guest refresh preserves the invited seat and private conversation scope", async ({ page, request }) => {
  const ids = await sample(request);
  const seats = (await (await request.get(`${API}/channels/${ids.channel_id}/seats`)).json() as Seat[]).filter(s => s.role === "character");
  const member = await request.post(`${API}/acts/${ids.act_id}/sub-channels`, { data: { kind: "private", member_seat_ids: [seats[0].id, seats[1].id] } });
  const hidden = await request.post(`${API}/acts/${ids.act_id}/sub-channels`, { data: { kind: "private", member_seat_ids: [seats[1].id, seats[2].id] } });
  const memberId = (await member.json()).id as string;
  const hiddenId = (await hidden.json()).id as string;
  await request.post(`${API}/sub-channels/${hiddenId}/messages`, { data: { text: "PRIVATE_OTHER_SEATS_ONLY" } });
  const invite = await request.post(`${API}/channels/${ids.channel_id}/invites`, { data: { seat_id: seats[0].id } });
  const url = (await invite.json()).url as string;
  await page.goto(new URL(url, page.url() === "about:blank" ? "http://127.0.0.1:18765" : page.url()).pathname);
  await page.getByRole("textbox", { name: "你的昵称" }).fill("回归访客");
  await page.getByRole("button", { name: "接受邀请并进入剧场", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/theatre/${ids.channel_id}`));
  await expect(page.getByText("PRIVATE_OTHER_SEATS_ONLY", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^继续推演/ })).toHaveCount(0);
  await page.reload();
  await expect(page).toHaveURL(new RegExp(`/theatre/${ids.channel_id}`));
  const session = await page.evaluate(() => JSON.parse(sessionStorage.getItem("fireside.guest-session.v1") ?? "null") as { token: string; seatId: string });
  expect(session.seatId).toBe(seats[0].id);
  const visible = await request.get(`${API}/acts/${ids.act_id}/sub-channels`, { headers: { Authorization: `Bearer ${session.token}` } });
  expect((await visible.json()).map((item: { id: string }) => item.id)).toEqual([memberId]);
  await page.getByRole("button", { name: /^私下对话 \d/ }).click();
  await page.getByRole("textbox", { name: "对话内容", exact: true }).fill("GUEST_PRIVATE_MESSAGE");
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await page.getByRole("dialog", { name: "私下对话", exact: true }).getByRole("button", { name: "收起", exact: true }).click();
  await page.getByRole("button", { name: "私下（1 条）", exact: true }).click();
  await expect(page.getByText(/GUEST_PRIVATE_MESSAGE/)).toBeVisible();
  const denied = await request.get(`${API}/sub-channels/${hiddenId}`, { headers: { Authorization: `Bearer ${session.token}` } });
  expect(denied.status()).toBe(403);
  await expect(page.getByText("PRIVATE_OTHER_SEATS_ONLY", { exact: true })).toHaveCount(0);
});

test("invalid branch is corrected and the narrow shell keeps its controls reachable", async ({ page, request }, testInfo) => {
  const ids = await sample(request);
  await page.goto(`/channels/${ids.channel_id}?branch=brn_missing`);
  await expect(page).toHaveURL(new RegExp(`branch=${ids.branch_id}`));
  await expect(page.getByRole("button", { name: /^继续推演/ })).toBeVisible();
  const dimensions = await page.evaluate(() => ({ viewport: innerWidth, document: document.documentElement.scrollWidth }));
  expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport + 1);
  if (process.env.FIRESIDE_VISUAL_CONFIRM === "1") await page.screenshot({ path: testInfo.outputPath("stage.png"), fullPage: true });
});

test("story typography stays on the manuscript and event details remain reachable", async ({ page, request }, testInfo) => {
  const ids = await sample(request);
  const currentTheme = await (await request.get(`${API}/channels/${ids.channel_id}/theme`)).json();
  const themed = await request.put(`${API}/channels/${ids.channel_id}/theme`, { data: {
    name: "阅读主题", expected_revision: currentTheme.revision,
    spec: { ...DEFAULT_THEME, typography: "sans", light: { ...DEFAULT_THEME.light, surface: "#eaf0ff" }, dark: { ...DEFAULT_THEME.dark, surface: "#172033" } },
  } });
  expect(themed.ok()).toBeTruthy();
  await page.goto(`/channels/${ids.channel_id}?branch=${ids.branch_id}`);
  await page.getByRole("button", { name: /^继续推演/ }).click();
  await expect(page.locator(".stage-dock .button-primary").filter({ hasText: "这一幕定稿" })).toBeEnabled();
  for (const mode of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: mode });
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "首页", exact: true })).toBeVisible();
    const shell = await page.locator(".app-sidebar").evaluate((element) => ({ font: getComputedStyle(element).fontFamily }));
    await page.goto(`/channels/${ids.channel_id}?branch=${ids.branch_id}`);
    const manuscript = page.getByRole("article");
    await expect.poll(() => manuscript.evaluate(element => getComputedStyle(element).getPropertyValue("--fs-color-surface").trim())).toBe(mode === "light" ? "rgb(234, 240, 255)" : "rgb(23, 32, 51)");
    expect(await page.locator(".app-sidebar").evaluate((element) => ({ font: getComputedStyle(element).fontFamily }))).toEqual(shell);
    const bounds = await page.evaluate(() => ({ viewport: innerWidth, width: document.documentElement.scrollWidth, manuscriptTop: document.querySelector(".script-paper")!.getBoundingClientRect().top, textTop: document.querySelector(".script-event-speech")!.getBoundingClientRect().top, height: innerHeight }));
    expect(bounds.width).toBeLessThanOrEqual(bounds.viewport + 1);
    expect(bounds.manuscriptTop).toBeLessThan(bounds.height - 100);
    expect(bounds.textTop).toBeLessThan(bounds.height - 100);
    if (process.env.FIRESIDE_VISUAL_CONFIRM === "1") await page.screenshot({ path: testInfo.outputPath(`stage-${mode}.png`), fullPage: true });
  }
  await expect(page.getByRole("link", { name: /查看第 .* 条事件的详情/ })).toHaveCount(0);
  await page.getByRole("button", { name: "本幕操作", exact: true }).click();
  await page.getByRole("menuitem", { name: "查看事件", exact: true }).click();
  await expect(page.getByRole("link", { name: /查看第 .* 条事件的详情/ }).first()).toBeVisible();
  await page.getByRole("button", { name: "本幕操作", exact: true }).click();
  await page.getByRole("menuitem", { name: "返回阅读", exact: true }).click();
  await expect(page.getByRole("link", { name: /查看第 .* 条事件的详情/ })).toHaveCount(0);
  await page.getByRole("button", { name: "本幕操作", exact: true }).click();
  await page.getByRole("menuitem", { name: "查看事件", exact: true }).click();
  await page.getByRole("link", { name: /查看第 .* 条事件的详情/ }).first().click();
  await expect(page).toHaveURL(/\/world\?.*event=/);
  await expect(page.getByRole("tab", { name: "事件记录", exact: true })).toHaveAttribute("aria-selected", "true");
});
