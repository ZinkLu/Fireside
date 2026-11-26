import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { API, sampleVersion, watchErrors } from "./helpers";

interface GameRef {
  id: string;
}

async function clearGames(request: APIRequestContext) {
  const games: GameRef[] = await (await request.get(`${API}/games`)).json();

  for (const game of games) {
    const res = await request.delete(`${API}/games/${game.id}`);
    expect(res.ok()).toBe(true);
  }
}

async function createHumanGmGame(request: APIRequestContext, versionId: string, title: string, key: string): Promise<string> {
  const res = await request.post(`${API}/module-versions/${versionId}/games`, {
    data: {
      title,
      seats: [{ entity_id: null, role: "gm", occupant: "me" }],
      client_key: key,
    },
  });

  expect(res.ok(), await res.text()).toBe(true);
  const created: GameRef = await res.json();

  return created.id;
}

async function assertNoOverflowAndNavVisible(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);

  const nav = page.getByRole("navigation", { name: "主导航" });
  const viewportWidth = page.viewportSize()?.width ?? 1280;

  for (const label of ["大厅", "最近对局", "工坊", "设置"]) {
    const link = nav.getByRole("link", { name: label, exact: true });
    await expect(link).toBeVisible();
    const box = await link.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(viewportWidth + 1);
  }
}

test.beforeEach(async ({ request }) => {
  await clearGames(request);
});

test.afterEach(async ({ page, request }) => {
  await page.goto("about:blank");
  await clearGames(request);
});

test("Lobby shows at most the most recently updated active game without seal/spine and Recent Games lists all games by recency @smoke", async ({ page, request }) => {
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);
  const stamp = Date.now().toString(36);

  const firstActive = await createHumanGmGame(request, versionId, "局一·较早创建但刚更新", `issue36-a1-${stamp}`);
  await new Promise((resolve) => { setTimeout(resolve, 25); });
  const secondActive = await createHumanGmGame(request, versionId, "局二·次新进行中", `issue36-a2-${stamp}`);
  await new Promise((resolve) => { setTimeout(resolve, 25); });
  const endedGame = await createHumanGmGame(request, versionId, "局三·最新已结束", `issue36-e1-${stamp}`);

  // Bump firstActive's updated_at after secondActive via scene update, then end endedGame last so endedGame is newest overall.
  await new Promise((resolve) => { setTimeout(resolve, 25); });

  const bump = await request.post(`${API}/games/${firstActive}/scene`, {
    data: { group: "main", title: "雪夜后院", time: "三更", client_key: `issue36-bump-${stamp}` },
  });

  expect(bump.ok()).toBe(true);

  await new Promise((resolve) => { setTimeout(resolve, 25); });
  const endRes = await request.post(`${API}/games/${endedGame}/end`);
  expect(endRes.ok()).toBe(true);

  for (const viewport of [
    { width: 1280, height: 800 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto("/");

    const nav = page.getByRole("navigation", { name: "主导航" });
    await expect(nav.locator(".fs-nav__brand")).toHaveText("Fireside");
    await expect(page.getByRole("heading", { name: "大厅", level: 1 })).toBeVisible();
    await expect(page.locator(".fs-page-head__meta")).toHaveText("2 局进行中");
    await assertNoOverflowAndNavVisible(page);

    // Exactly one active hero card (most recently updated active game), followed directly by 全部冒险.
    const hero = page.locator(".fs-lobby-hero");
    await expect(hero).toHaveCount(1);
    await expect(hero).toContainText("局一·较早创建但刚更新");
    await expect(hero).not.toContainText("局二·次新进行中");
    await expect(hero).not.toContainText("局三·最新已结束");
    await expect(hero.locator(".fs-procedural-seal")).toHaveCount(0);
    await expect(hero.locator(".fs-procedural-cover__spine")).toHaveCount(0);
    await expect(page.getByRole("region", { name: "其他对局" })).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "其他对局" })).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "全部冒险", level: 2 })).toBeVisible();

    // Continue link stays keyboard-focusable and navigates to the table.
    const continueHero = hero.getByRole("link", { name: "继续这一局" });
    await continueHero.focus();
    await expect(continueHero).toBeFocused();

    // Navigate via main nav to 最近对局.
    await nav.getByRole("link", { name: "最近对局", exact: true }).click();
    await expect(page).toHaveURL(/\/games$/);
    await expect(page.getByRole("heading", { name: "最近对局", level: 1 })).toBeVisible();
    await expect(page.locator(".fs-page-head__meta")).toHaveText("3 局");
    await assertNoOverflowAndNavVisible(page);

    const rows = page.locator(".fs-game-row");
    await expect(rows).toHaveCount(3);
    await expect(rows.locator(".fs-procedural-seal")).toHaveCount(0);
    await expect(rows.locator(".fs-procedural-cover__spine")).toHaveCount(0);

    const titles = await rows.locator(".fs-game-row__title").allTextContents();
    expect(titles).toEqual(["局三·最新已结束", "局一·较早创建但刚更新", "局二·次新进行中"]);

    const reviewLink = rows.nth(0).getByRole("link", { name: "回看", exact: true });
    const continueLink = rows.nth(1).getByRole("link", { name: "继续", exact: true });
    await reviewLink.focus();
    await expect(reviewLink).toBeFocused();
    await continueLink.focus();
    await expect(continueLink).toBeFocused();
  }

  // Verify continue -> table -> back to 大厅, and review -> ended table -> back to 大厅.
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/games");
  await page.locator(".fs-game-row").filter({ hasText: "局二·次新进行中" }).getByRole("link", { name: "继续", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/play/${secondActive}$`));
  await page.getByRole("link", { name: "返回大厅" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "大厅", level: 1 })).toBeVisible();

  await page.goto("/games");
  await page.locator(".fs-game-row").filter({ hasText: "局三·最新已结束" }).getByRole("link", { name: "回看", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/play/${endedGame}$`));
  await expect(page.getByText("这一局结束了").first()).toBeVisible();
  await page.getByRole("link", { name: "返回大厅" }).click();
  await expect(page).toHaveURL(/\/$/);

  expect(errors).toEqual([]);
});

test("Ended-only and empty states keep the lobby focused on All Adventures and route older or empty history through Recent Games", async ({ page, request }) => {
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);
  const stamp = Date.now().toString(36);

  // State A: zero games (desktop & narrow)
  for (const viewport of [
    { width: 1280, height: 800 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "大厅", level: 1 })).toBeVisible();
    await expect(page.locator(".fs-lobby-hero")).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "全部冒险", level: 2 })).toBeVisible();
    await assertNoOverflowAndNavVisible(page);

    await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: "最近对局", exact: true }).click();
    await expect(page).toHaveURL(/\/games$/);
    await expect(page.getByRole("heading", { name: "最近对局", level: 1 })).toBeVisible();
    await expect(page.getByRole("heading", { name: "尚未开始对局" })).toBeVisible();
    await assertNoOverflowAndNavVisible(page);

    await page.getByRole("link", { name: "返回大厅" }).click();
    await expect(page).toHaveURL(/\/$/);
  }

  // Verify character select back button says 返回大厅.
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/play/new/${versionId}`);
  const backFromLobby = page.getByRole("link", { name: "返回大厅" });
  await expect(backFromLobby).toBeVisible();
  await backFromLobby.click();
  await expect(page).toHaveURL(/\/$/);

  // State B: ended-only game (desktop & narrow)
  const endedId = await createHumanGmGame(request, versionId, "仅有一场已结束", `issue36-only-ended-${stamp}`);
  const ended = await request.post(`${API}/games/${endedId}/end`);
  expect(ended.ok()).toBe(true);

  for (const viewport of [
    { width: 1280, height: 800 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "大厅", level: 1 })).toBeVisible();
    await expect(page.locator(".fs-page-head__meta")).toHaveCount(0);
    await expect(page.locator(".fs-lobby-hero")).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "全部冒险", level: 2 })).toBeVisible();
    await assertNoOverflowAndNavVisible(page);

    await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: "最近对局", exact: true }).click();
    await expect(page).toHaveURL(/\/games$/);
    const row = page.locator(".fs-game-row").filter({ hasText: "仅有一场已结束" });
    await expect(row).toBeVisible();
    await expect(row.getByRole("link", { name: "回看", exact: true })).toBeVisible();
    await assertNoOverflowAndNavVisible(page);
  }

  expect(errors).toEqual([]);
});
