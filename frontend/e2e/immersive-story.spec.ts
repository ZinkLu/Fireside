import { expect, test, type Locator, type Page } from "@playwright/test";
import type { GameDetail, GameEvent } from "@fireside/api-client";
import { API, readToLatest, sampleVersion, watchErrors } from "./helpers";

async function loaded(image: Locator) {
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate((el) => el instanceof HTMLImageElement && el.complete && el.naturalWidth > 0)).toBe(true);
}

async function switchView(page: Page, immersive: boolean) {
  const region = page.getByRole("region", { name: immersive ? "这一局的记录" : "此刻的故事" });
  await region.evaluate((el, end) => { el.scrollTop = end ? el.scrollHeight : 0; }, immersive);
  await region.press(immersive ? "PageDown" : "PageUp");
  await expect(page.getByRole("region", { name: immersive ? "此刻的故事" : "这一局的记录" })).toBeVisible();
  await expect(page.locator("html[data-story-transition]")).toHaveCount(0);
}

async function drainPlayback(page: Page) {
  for (let i = 0; i < 20; i++) {
    const advance = page.locator("[data-testid='dock-notice'], [data-testid='story-advance']");

    if (await advance.count() === 0) return;
    await advance.first().click();
  }

  await expect(page.locator("[data-testid='dock-notice'], [data-testid='story-advance']")).toHaveCount(0);
}

for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test(`Immersive Story Table preserves GM draft and submission at ${viewport.width}px`, async ({ page, request }, testInfo) => {
    await page.setViewportSize(viewport);
    const errors = watchErrors(page);
    const version = await sampleVersion(request);

    const game: GameDetail = await (await request.post(`${API}/module-versions/${version}/games`, {
      data: { seats: [{ occupant: "me", role: "gm" }] },
    })).json();

    const endpoint = `${API}/games/${game.id}`;

    try {
      expect((await request.post(`${endpoint}/scene`, { data: { title: "春风亭·雪夜", time: "一更", place: "春风亭" } })).ok()).toBe(true);
      expect((await request.post(`${endpoint}/npc-lines`, { data: { name: "杜知礼", speech: "风雪封路，先喝一盏热茶。" } })).ok()).toBe(true);
      await page.goto(`/play/${game.id}`);
      const input = page.getByRole("textbox", { name: "GM 说" });
      await input.fill("门外响起了急促的叩门声。");
      await input.evaluate((el) => { el.setAttribute("data-draft-node", "preserved"); });
      await switchView(page, true);
      await expect(input).toHaveValue("门外响起了急促的叩门声。");
      await expect(input).toHaveAttribute("data-draft-node", "preserved");
      const stage = page.getByRole("region", { name: "此刻的场景" });
      const story = page.getByRole("region", { name: "此刻的故事" });
      const art = page.locator("[data-testid='table-backdrop-img']:not([data-leaving])");
      await loaded(art);
      await loaded(stage.getByRole("img", { name: "杜知礼", exact: true }));
      await expect(story).toContainText("风雪封路，先喝一盏热茶。");
      const oldArt = await art.getAttribute("src");

      expect((await request.post(`${endpoint}/scene`, { data: { title: "沈宅·夜访", time: "二更", place: "沈宅", image: "沈宅·正堂暖炕病室" } })).ok()).toBe(true);
      expect((await request.post(`${endpoint}/npc-lines`, { data: { name: "沈平", speech: "请进，屋里暖和。" } })).ok()).toBe(true);
      await switchView(page, false);
      await expect(page.getByRole("region", { name: "这一局的记录" })).toContainText("风雪封路，先喝一盏热茶。");
      await switchView(page, true);
      await expect(input).toHaveValue("门外响起了急促的叩门声。");
      await expect(stage.getByRole("heading", { name: "沈宅·夜访" })).toBeVisible();
      await expect(art).not.toHaveAttribute("src", oldArt!);
      await loaded(stage.getByRole("img", { name: "沈平", exact: true }));
      await expect(story).toContainText("请进，屋里暖和。");
      await expect(art).toHaveCSS("opacity", "1");
      await expect.poll(() => art.evaluate((el) => el instanceof HTMLImageElement && el.currentSrc.endsWith("/wide.webp"))).toBe(true);
      const background = await art.boundingBox();
      const panel = await story.boundingBox();
      expect(background && panel && background.y < panel.y && background.y + background.height >= panel.y + panel.height).toBe(true);
      const stageBox = await stage.boundingBox();
      const inputBox = await input.boundingBox();
      expect(stageBox && inputBox && stageBox.y + stageBox.height <= inputBox.y).toBe(true);
      expect(inputBox && inputBox.y + inputBox.height < viewport.height).toBe(true);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: testInfo.outputPath(`immersive-${viewport.width}.png`), fullPage: true });

      // The same mounted form and client key submit once in immersive mode.
      await page.getByRole("form", { name: "GM 发言" }).getByRole("button", { name: "发送", exact: true }).click();
      await expect(input).toHaveValue("");
      await switchView(page, false);
      await expect(page.getByRole("region", { name: "这一局的记录" })).toContainText("门外响起了急促的叩门声。");
      const response: { events: GameEvent[] } = await (await request.get(`${endpoint}/events`)).json();
      expect(response.events.filter((event) => event.text === "门外响起了急促的叩门声。")).toHaveLength(1);

      // A failed portrait leaves the actual location visible behind the speaker's line.
      let failed = false;
      await page.route("**/stage-*.webp", async (route) => {
        failed = true;
        await route.abort("failed");
      });
      expect((await request.post(`${endpoint}/npc-lines`, { data: { name: "杜知礼", speech: "他指了指门外。" } })).ok()).toBe(true);
      await page.reload();
      await readToLatest(page, game.id);
      await switchView(page, true);
      await expect(story).toContainText("他指了指门外。");
      await expect.poll(() => failed).toBe(true);
      await expect(stage.locator("img")).toHaveCount(0);
      await loaded(art);
      await page.screenshot({ path: testInfo.outputPath(`failed-portrait-${viewport.width}.png`) });
      await page.unroute("**/stage-*.webp");

      expect((await request.post(`${endpoint}/scene`, { data: { title: "没有配图的街巷", place: "铁匠铺" } })).ok()).toBe(true);
      expect((await request.post(`${endpoint}/npc-lines`, { data: { name: "过路脚夫", speech: "向前走。" } })).ok()).toBe(true);
      await drainPlayback(page);
      await expect(stage.locator("img")).toHaveCount(0);
      await expect(story).toContainText("向前走。");
      await expect(input).toBeVisible();
      expect(errors).toEqual([]);
    } finally {
      await request.delete(endpoint);
    }
  });
}

test("Guest playback and player speech/action drafts survive switching without duplicate submissions", async ({ page, request }, testInfo) => {
  const errors = watchErrors(page);
  const version = await sampleVersion(request);
  const lobby: { seats: { name: string; entity_id: string }[] } = await (await request.get(`${API}/module-versions/${version}/lobby`)).json();
  const fang = lobby.seats.find((seat) => seat.name === "方小满");

  if (!fang) throw new Error("Expected Spring Pavilion player");

  const game: GameDetail = await (await request.post(`${API}/module-versions/${version}/games`, {
    data: { seats: [{ occupant: "me", role: "gm" }, { occupant: "open", entity_id: fang.entity_id }] },
  })).json();

  const endpoint = `${API}/games/${game.id}`;
  const seat = game.seats.find((item) => item.name === "方小满");

  if (!seat) throw new Error("Expected open seat");

  try {
    await request.post(`${endpoint}/scene`, { data: { title: "春风亭", place: "春风亭", members: [seat.id] } });
    await request.post(`${endpoint}/npc-lines`, { data: { name: "杜知礼", speech: "风雪未停。" } });
    const invite: { url: string } = await (await request.post(`${endpoint}/seats/${seat.id}/invites`, { data: {} })).json();
    await page.goto(new URL(invite.url).pathname);
    await page.getByLabel("你的名字").fill("小满访客");
    await page.getByRole("button", { name: "加入对局" }).click();
    await page.waitForURL(new RegExp(`/play/${game.id}$`));
    // Read what happened before joining; the composer returns once no beats are queued.
    await readToLatest(page, game.id);
    const input = page.getByRole("textbox", { name: "方小满说" });
    await input.fill("我去门口看看。");
    const action = page.getByRole("textbox", { name: "方小满做" });
    await action.fill("握紧刀鞘。");
    await switchView(page, true);
    const stage = page.getByRole("region", { name: "此刻的场景" });
    const art = page.locator("[data-testid='table-backdrop-img']:not([data-leaving])");
    await loaded(art);
    const dock = page.locator("[data-testid='story-surface'][data-view='immersive'] > [data-testid='story-dock']");
    const composing = await dock.boundingBox();
    const before = await art.getAttribute("src");
    await request.post(`${endpoint}/npc-lines`, { data: { name: "杜知礼", speech: "先听我把事情说清楚。".repeat(100) } });
    await expect(page.locator("[data-testid='dock-notice'], [data-testid='story-advance']").first()).toBeVisible();
    expect(await dock.boundingBox()).toEqual(composing);
    await request.post(`${endpoint}/scene`, { data: { title: "沈宅", place: "沈宅", members: [seat.id] } });
    await request.post(`${endpoint}/npc-lines`, { data: { name: "沈平", speech: "请进，屋里暖和。" } });
    await expect(art).toHaveAttribute("src", before!);
    await switchView(page, false);
    await expect(input).toHaveValue("我去门口看看。");
    await expect(action).toHaveValue("握紧刀鞘。");
    await switchView(page, true);
    await expect(art).toHaveAttribute("src", before!);
    await expect(stage.getByRole("img", { name: "杜知礼", exact: true })).toBeVisible();
    await drainPlayback(page);
    await expect(stage.getByRole("heading", { name: "沈宅", exact: true })).toBeVisible();
    await loaded(stage.getByRole("img", { name: "沈平", exact: true }));
    await expect(input).toHaveValue("我去门口看看。");
    await expect(action).toHaveValue("握紧刀鞘。");
    await page.screenshot({ path: testInfo.outputPath("immersive-player.png"), fullPage: true });
    // The GM gives the guest the floor; the drafts survived until now.
    expect((await request.post(`${endpoint}/call`, { data: { seat_ids: [seat.id] } })).ok()).toBe(true);
    const submit = page.getByRole("form", { name: "发言", exact: true }).getByRole("button", { name: "发送", exact: true });
    await expect(submit).toBeEnabled();
    const pending: GameDetail = await (await request.get(endpoint)).json();
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.evaluate(() => {
      const root = document.documentElement;
      new MutationObserver(() => { root.dataset.sawSlide = "yes"; }).observe(root, { attributes: true, attributeFilter: ["data-story-transition"] });
    });
    await switchView(page, false);
    await switchView(page, true);
    await expect(page.locator("html")).not.toHaveAttribute("data-saw-slide", "yes");
    await expect(input).toHaveValue("我去门口看看。");
    await expect(action).toHaveValue("握紧刀鞘。");
    const restored: GameDetail = await (await request.get(endpoint)).json();
    expect(restored.pending_speakers).toEqual([seat.id]);
    expect(restored.last_seq).toBe(pending.last_seq);
    await page.screenshot({ path: testInfo.outputPath("pending-player-turn.png") });
    await submit.click();
    await expect(input).toHaveValue("");
    await switchView(page, false);
    await expect(page.getByRole("region", { name: "这一局的记录" })).toContainText("我去门口看看。");
    const events: { events: GameEvent[] } = await (await request.get(`${endpoint}/events`)).json();
    expect(events.events.filter((event) => event.text === "我去门口看看。")).toHaveLength(1);
    expect(events.events.filter((event) => event.text === "握紧刀鞘。")).toHaveLength(1);
    expect(errors).toEqual([]);
  } finally {
    await request.delete(endpoint);
  }
});
