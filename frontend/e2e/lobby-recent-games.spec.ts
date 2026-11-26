import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { API, sampleVersion, watchErrors } from "./helpers";

const viewports = [{ width: 1440, height: 900 }, { width: 390, height: 844 }];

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

async function createHumanGmGame(request: APIRequestContext, versionId: string, title: string, playerId?: string): Promise<string> {
  const res = await request.post(`${API}/module-versions/${versionId}/games`, {
    data: {
      title,
      seats: [
        { entity_id: null, role: "gm", occupant: "me" },
        ...(playerId ? [{ entity_id: playerId, role: "player", occupant: "ai" }] : []),
      ],
    },
  });

  expect(res.ok(), await res.text()).toBe(true);
  const created: GameRef = await res.json();

  return created.id;
}

async function assertLobbyNavigation(page: Page) {
  const nav = page.getByRole("navigation", { name: "主导航" });
  await expect(nav.locator(".fs-nav__brand")).toHaveText("Fireside");
  await expect(nav.getByRole("link", { name: "最近对局" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "大厅", exact: true })).toHaveAttribute("aria-current", "page");
  const viewportWidth = page.viewportSize()!.width;

  for (const label of ["大厅", "工坊", "设置"]) {
    const link = nav.getByRole("link", { name: label, exact: true });
    await expect(link).toBeVisible();
    const box = (await link.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(viewportWidth + 1);
  }

  const overflow = await page.locator("#workspace").evaluate(el => el.scrollWidth - el.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
}

async function expectCenteredInitial(avatar: Locator, initial: string) {
  const label = avatar.locator(".fs-avatar__char");
  await expect(label).toHaveText(initial);

  const offset = await label.evaluate(async el => {
    await document.fonts.ready;
    const style = getComputedStyle(el);
    const context = document.createElement("canvas").getContext("2d")!;
    context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    const ink = context.measureText(el.textContent ?? "");

    // An empty inline block sits on the painted text's baseline.
    const marker = document.createElement("span");
    marker.style.display = "inline-block";
    el.append(marker);
    const baseline = marker.getBoundingClientRect().bottom;
    marker.remove();

    const circle = el.parentElement!.getBoundingClientRect();
    const inkCenter = baseline + (ink.actualBoundingBoxDescent - ink.actualBoundingBoxAscent) / 2;

    return inkCenter - (circle.top + circle.height / 2);
  });

  expect(Math.abs(offset)).toBeLessThanOrEqual(1);
}

test.beforeEach(async ({ request }) => {
  await clearGames(request);
});

test.afterEach(async ({ page, request }) => {
  await page.goto("about:blank");
  await clearGames(request);
});

test("The lobby features the latest active game and puts all other games in its recent menu @smoke", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);
  const lobby: { seats: { name: string; entity_id: string }[] } = await (await request.get(`${API}/module-versions/${versionId}/lobby`)).json();
  const player = lobby.seats.find(seat => seat.name === "柳残阳")!;
  const current = await createHumanGmGame(request, versionId, "雪夜后院", player.entity_id);
  const older = await createHumanGmGame(request, versionId, "山中客栈");
  const ended = await createHumanGmGame(request, versionId, "渡口往事");

  // The latest update overall is an ended game. The featured active game was created first.
  expect((await request.post(`${API}/games/${current}/scene`, { data: { group: "main", title: "灯下" } })).ok()).toBe(true);
  expect((await request.post(`${API}/games/${ended}/end`)).ok()).toBe(true);

  const hero = page.locator(".fs-lobby-hero");
  const menu = page.getByRole("navigation", { name: "最近对局" });
  const entries = menu.getByRole("link");
  const adventures = page.getByRole("region", { name: "全部冒险" });

  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "大厅", level: 1 })).toBeVisible();
    await expect(page.locator(".fs-page-head__meta")).toHaveText("2 局进行中");
    await expect(hero).toHaveCount(1);
    await expect(hero.getByRole("link", { name: "继续这一局" })).toHaveAttribute("href", `/play/${current}`);
    await expectCenteredInitial(hero.getByRole("img", { name: player.name }), "柳");
    await expect(adventures.getByRole("article").first()).toBeVisible();
    await expect(page.locator("main .fs-procedural-seal, main .fs-procedural-cover__spine")).toHaveCount(0);
    await assertLobbyNavigation(page);

    if (viewport.width === 390) {
      await expect(menu.getByRole("list")).toBeHidden();
      await menu.locator("summary").press("Enter");
    } else {
      const menuBox = (await menu.boundingBox())!;
      const heroBox = (await hero.boundingBox())!;
      expect(menuBox.x + menuBox.width).toBeLessThan(heroBox.x);
      expect(menuBox.y).toBeCloseTo(heroBox.y, 0);
    }

    await expect(entries).toHaveCount(2);
    await expect(entries.nth(0)).toHaveAccessibleName(/渡口往事.*回看/);
    await expect(entries.nth(0)).toHaveAttribute("href", `/play/${ended}`);
    await expect(entries.nth(1)).toHaveAccessibleName(/山中客栈.*继续/);
    await expect(entries.nth(1)).toHaveAttribute("href", `/play/${older}`);
    await entries.nth(1).focus();
    await expect(entries.nth(1)).toBeFocused();
  }

  await entries.nth(1).press("Enter");
  await expect(page).toHaveURL(new RegExp(`/play/${older}$`));
  await page.getByRole("link", { name: "返回大厅" }).click();
  await page.setViewportSize(viewports[0]);
  await menu.getByRole("link", { name: /渡口往事/ }).getByText(/回看/).click();
  await expect(page).toHaveURL(new RegExp(`/play/${ended}$`));
  await expect(page.getByText("这一局结束了").first()).toBeVisible();
  await page.getByRole("link", { name: "返回大厅" }).click();

  await menu.getByRole("button", { name: "渡口往事的操作" }).click();
  await page.getByRole("menuitem", { name: "删除这一局" }).click();
  await page.getByRole("button", { name: "确认删除" }).click();
  await expect(entries).toHaveCount(1);
  await expect(entries).toHaveAttribute("href", `/play/${older}`);
  expect(errors).toEqual([]);
});

test("The recent menu appears only when the lobby has another game to open", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  const menu = page.getByRole("navigation", { name: "最近对局" });
  const hero = page.locator(".fs-lobby-hero");
  const adventures = page.getByRole("heading", { name: "全部冒险", level: 2 });

  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    await page.goto("/");
    await expect(adventures).toBeVisible();
    await expect(hero).toHaveCount(0);
    await expect(menu).toHaveCount(0);
  }

  const id = await createHumanGmGame(request, versionId, "雪夜残卷");
  await page.reload();
  await expect(hero).toContainText("雪夜残卷");
  await expect(menu).toHaveCount(0);

  expect((await request.post(`${API}/games/${id}/end`)).ok()).toBe(true);

  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    await page.reload();
    await expect(adventures).toBeVisible();
    await expect(hero).toHaveCount(0);
    await expect(menu).toBeVisible();

    if (viewport.width === 390) await menu.locator("summary").click();
    await expect(menu.getByRole("link", { name: /雪夜残卷.*回看/ })).toHaveAttribute("href", `/play/${id}`);
  }

  await page.goto(`/play/new/${versionId}`);
  await page.getByRole("link", { name: "返回大厅" }).click();
  await expect(page).toHaveURL(/\/$/);
});
