import { expect, test, type APIRequestContext, type Locator } from "@playwright/test";

const API = "/api/v1";
interface SampleIds { world_id: string; channel_id: string; branch_id: string; act_id: string }
interface Seat { id: string; role: string; entity: { name: string } | null }
interface Trace { act_id: string | null; seat_id: string | null }

async function sample(request: APIRequestContext): Promise<SampleIds> {
  const response = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  expect(response.status()).toBe(201);
  return response.json();
}

async function expectLoadedCover(card: Locator) {
  await card.scrollIntoViewIfNeeded();
  const image = card.locator(".library-cover img");
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate((node: HTMLImageElement) => node.complete && node.naturalWidth > 0)).toBe(true);
}

test("library displays persisted world and story covers and retains navigation when an image fails", async ({ page, request }) => {
  const ids = await sample(request);
  const marker = `封面验收${ids.channel_id.slice(-6)}`;
  expect((await request.patch(`${API}/worlds/${ids.world_id}`, { data: { name: `${marker}世界` } })).ok()).toBeTruthy();
  expect((await request.patch(`${API}/channels/${ids.channel_id}`, { data: { title: `${marker}剧本` } })).ok()).toBeTruthy();
  // A real PNG from a blank browser surface exercises upload, thumbnailing and authenticated media delivery.
  const uploaded = await request.post(`${API}/worlds/${ids.world_id}/media`, { multipart: {
    file: { name: "cover.png", mimeType: "image/png", buffer: await page.screenshot({ clip: { x: 0, y: 0, width: 32, height: 32 } }) },
    title: "封面回归素材", role: "cover",
  } });
  expect(uploaded.status()).toBe(201);
  const asset = await uploaded.json() as { id: string };
  for (const target of [{ kind: "world", id: ids.world_id }, { kind: "channel", id: ids.channel_id }]) {
    const binding = await request.post(`${API}/worlds/${ids.world_id}/media/bindings`, { data: {
      asset_id: asset.id, target, slot: "cover", knowledge: { scope: "common", known_by: [] },
    } });
    expect(binding.ok()).toBeTruthy();
  }
  const book = page.locator(`.library-book:has(a.library-book-cover[href="/channels/${ids.channel_id}"])`);
  const document = page.locator(`.library-document:has(a.library-document-content[href="/worlds/${ids.world_id}"])`);
  await page.goto("/");
  await page.getByRole("searchbox", { name: "搜索世界与剧本" }).fill(marker);
  await expectLoadedCover(book);
  await expectLoadedCover(document);
  await page.goto("/?view=stories");
  await page.getByRole("searchbox", { name: "搜索剧本" }).fill(marker);
  await expectLoadedCover(book);
  await expect(page.locator(".library-document")).toHaveCount(0);
  await page.goto("/?view=worlds");
  await page.getByRole("searchbox", { name: "搜索世界" }).fill(marker);
  await expectLoadedCover(document);
  await expect(page.locator(".library-book")).toHaveCount(0);
  await page.route(`**/media/${asset.id}/content*`, (route) => route.abort());
  const failedImage = page.waitForRequest((item) => item.url().includes(`/media/${asset.id}/content`));
  await page.reload();
  await page.getByRole("searchbox", { name: "搜索世界" }).fill(marker);
  await document.scrollIntoViewIfNeeded();
  await failedImage;
  await expect(document.locator(".library-cover img")).toHaveCount(0);
  await document.locator(".library-document-content").click();
  await expect(page).toHaveURL(new RegExp(`/worlds/${ids.world_id}$`));
});

test("stage inspection follows the selected character and act and disappears in role view", async ({ page, request }, testInfo) => {
  const ids = await sample(request);
  const seats = (await (await request.get(`${API}/channels/${ids.channel_id}/seats`)).json() as Seat[]).filter((seat) => seat.role === "character");
  const seat = seats[1];
  const name = seat.entity!.name;
  await page.goto(`/channels/${ids.channel_id}`);
  await page.getByRole("button", { name: /^继续推演/ }).click();
  await expect(page.locator(".stage-dock .button-primary").filter({ hasText: "这一幕定稿" })).toBeEnabled();
  await page.getByRole("button", { name: `查看${name}的人物信息`, exact: true }).first().click();
  const inspector = page.getByRole("region", { name: "人物检查", exact: true });
  await expect(inspector).toBeVisible();
  await expect(inspector.locator(".character-choice").filter({ hasText: name })).toHaveAttribute("aria-pressed", "true");

  const openTraces = async (actId: string) => {
    const response = page.waitForResponse((item) => {
      const url = new URL(item.url());
      return url.pathname === `${API}/channels/${ids.channel_id}/agent-traces`
        && url.searchParams.get("act_id") === actId && url.searchParams.get("seat_id") === seat.id;
    });
    await inspector.getByRole("button", { name: "人物操作", exact: true }).click();
    await page.getByRole("menuitem", { name: "调用记录", exact: true }).click();
    const result = await response;
    expect(result.ok()).toBeTruthy();
    return await result.json() as Trace[];
  };
  const traces = await openTraces(ids.act_id);
  expect(traces.length).toBeGreaterThan(0);
  expect(traces.every((trace) => trace.act_id === ids.act_id && trace.seat_id === seat.id)).toBeTruthy();
  const drawer = page.getByRole("dialog", { name: /本幕调用记录/ });
  await drawer.getByRole("button", { name: "查看过程", exact: true }).first().click();
  await expect(drawer.getByRole("heading", { name: "上下文构建", exact: true })).toBeVisible();
  await drawer.getByRole("button", { name: "收起", exact: true }).click();

  // A later act has no calls yet: another act's trace must not appear in its inspector.
  expect((await request.post(`${API}/acts/${ids.act_id}/commit`)).ok()).toBeTruthy();
  const next = await request.post(`${API}/branches/${ids.branch_id}/acts`, { data: {
    title: "次日清晨", direction: { text: "核对昨晚各人的说法。", granularity: "intent" }, present_seat_ids: seats.map((item) => item.id),
  } });
  expect(next.status()).toBe(201);
  const nextAct = (await next.json() as { act: { id: string } }).act.id;
  await page.goto(`/channels/${ids.channel_id}?act=${nextAct}&branch=${ids.branch_id}`);
  const toggle = page.getByRole("button", { name: "人物", exact: true });
  if (await toggle.getAttribute("aria-expanded") !== "true") await toggle.click();
  await inspector.locator(".character-choice").filter({ hasText: name }).click();
  expect(await openTraces(nextAct)).toEqual([]);
  await expect(drawer.getByText("暂无调用记录。", { exact: true })).toBeVisible();
  await drawer.getByRole("button", { name: "收起", exact: true }).click();
  if (testInfo.project.name === "mobile") {
    await page.getByRole("dialog", { name: "人物", exact: true }).getByRole("button", { name: "收起", exact: true }).click();
    await page.getByRole("combobox", { name: "查看场次" }).click();
    await page.getByRole("option", { name: /第一幕/ }).click();
  } else {
    await page.getByRole("navigation", { name: "幕目录" }).getByRole("link", { name: /第一幕/ }).click();
  }
  await expect(page).toHaveURL(new RegExp(`act=${ids.act_id}`));
  await expect(page.locator(".stage-history-notice")).toContainText("历史幕");
  await page.locator(".stage-history-notice").getByRole("button", { name: "返回当前草稿", exact: true }).click();
  await expect(page.locator(".script-act")).toHaveCount(1);
  await page.getByRole("navigation", { name: "幕间翻页" }).getByRole("link", { name: /上一幕/ }).click();
  await expect(page).toHaveURL(new RegExp(`act=${ids.act_id}`));
  await page.getByRole("button", { name: `查看${name}的人物信息`, exact: true }).first().click();
  await inspector.getByRole("button", { name: "人物操作", exact: true }).click();
  await page.getByRole("menuitem", { name: "由我扮演", exact: true }).click();
  await expect(page.locator(".view-indicator, .mobile-role-name").filter({ visible: true }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "调用记录", exact: true })).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "剧本导航", includeHidden: true }).getByRole("group", { name: "管理", includeHidden: true })).toHaveCount(0);
});
