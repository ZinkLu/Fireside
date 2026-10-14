import { expect, test, type APIRequestContext, type Page, type WebSocketRoute } from "@playwright/test";

const API = "/api/v1";
type Sample = { channel_id: string; branch_id: string; act_id: string };
type Screen = { acts: { events: { id: string; run_id: string | null }[] }[] };

async function prepare(request: APIRequestContext, page: Page, control: object): Promise<Sample> {
  expect((await request.post("/__test/control", { data: control })).ok()).toBeTruthy();
  const response = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  expect(response.status()).toBe(201);
  const ids = await response.json() as Sample;
  await page.goto(`/channels/${ids.channel_id}?branch=${ids.branch_id}`);
  await expect(page.getByRole("button", { name: /^继续推演/ })).toBeEnabled();
  return ids;
}

async function start(page: Page, actId: string): Promise<string> {
  const response = page.waitForResponse(r => r.url().endsWith(`/acts/${actId}/runs`) && r.request().method() === "POST");
  await page.getByRole("button", { name: /^继续推演/ }).click();
  return (await (await response).json() as { id: string }).id;
}

async function eventIds(request: APIRequestContext, channelId: string): Promise<string[]> {
  const screen = await (await request.get(`${API}/channels/${channelId}/screen`)).json() as Screen;
  return screen.acts.flatMap(act => act.events.map(event => event.id));
}

test.afterEach(async ({ request }) => {
  await request.post("/__test/control", { data: {} });
});

test("a failed run removes streamed events and refresh cannot replay rolled-back text", async ({ page, request }) => {
  const ids = await prepare(request, page, { latency_ms: 200, fail_on_call: [7] });
  const before = await eventIds(request, ids.channel_id);
  const runId = await start(page, ids.act_id);
  await expect.poll(() => eventIds(request, ids.channel_id)).not.toEqual(before);
  await expect.poll(async () => (await (await request.get(`${API}/runs/${runId}`)).json() as { status: string }).status).toBe("failed");
  await expect.poll(() => eventIds(request, ids.channel_id)).toEqual(before);
  await expect(page.getByText("上次推演失败，可以重试。", { exact: true })).toBeVisible();
  await expect(page.locator(".script-event")).toHaveCount(before.length);
  await page.reload();
  await expect(page.getByRole("button", { name: /^继续推演/ })).toBeEnabled();
  await expect(page.locator(".script-event")).toHaveCount(before.length);
  await request.post("/__test/control", { data: {} });
  await page.getByRole("button", { name: /^继续推演/ }).click();
  await expect(page.locator(".stage-dock .button-primary").filter({ hasText: "这一幕定稿" })).toBeEnabled();
});

test("cancelling an active run rolls back partial output and remains cancelled after reload", async ({ page, request }) => {
  const ids = await prepare(request, page, { latency_ms: 800 });
  const before = await eventIds(request, ids.channel_id);
  const runId = await start(page, ids.act_id);
  await expect(page.locator(".script-event-speech").first()).toBeVisible();
  await page.getByRole("button", { name: "停止推演", exact: true }).click();
  await expect.poll(async () => (await (await request.get(`${API}/runs/${runId}`)).json() as { status: string }).status).toBe("cancelled");
  await expect.poll(() => eventIds(request, ids.channel_id)).toEqual(before);
  await expect(page.locator(".script-event")).toHaveCount(before.length);
  await page.reload();
  await expect(page.getByRole("button", { name: /^继续推演/ })).toBeEnabled();
  await expect(page.locator(".script-event")).toHaveCount(before.length);
});

test("a dropped realtime connection reconnects and receives events written during the gap once", async ({ page, request }) => {
  const connections: { page: WebSocketRoute; server: WebSocketRoute }[] = [];
  await page.routeWebSocket(/\/api\/v1\/ws$/, (ws) => { connections.push({ page: ws, server: ws.connectToServer() }); });
  const ids = await prepare(request, page, {});
  const before = "断线前的公开旁白";
  expect((await request.post(`${API}/acts/${ids.act_id}/narration`, { data: { text: before } })).ok()).toBeTruthy();
  await expect(page.getByText(before, { exact: true })).toHaveCount(1);
  expect(connections).toHaveLength(1);
  // 断开后客户端退避约 1 秒再连：这段时间里写入的旁白要靠游标补发
  await connections[0].page.close({ code: 4000, reason: "test drop" });
  await connections[0].server.close();
  const marker = "断线期间的公开旁白";
  const write = await request.post(`${API}/acts/${ids.act_id}/narration`, { data: { text: marker } });
  expect(write.ok()).toBeTruthy();
  await expect.poll(() => connections.length).toBe(2);
  await expect(page.getByText(marker, { exact: true })).toHaveCount(1);
  await page.reload();
  await expect(page.getByText(marker, { exact: true })).toHaveCount(1);
  await expect(page.getByText(before, { exact: true })).toHaveCount(1);
});
