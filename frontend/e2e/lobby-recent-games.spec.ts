import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { API, sampleVersion, watchErrors } from "./helpers";

const viewports = [{ width: 1440, height: 900 }, { width: 390, height: 844 }];

interface GameRef {
  id: string;
}

async function clearGames(request: APIRequestContext) {
  let cursor: string | null = null;

  do {
    const params = new URLSearchParams({ limit: "100" });

    if (cursor) params.set("cursor", cursor);

    const page: { items: GameRef[]; next_cursor: string | null } = await (await request.get(`${API}/games`, {
      params,
    })).json();

    for (const game of page.items) {
      const res = await request.delete(`${API}/games/${game.id}`);
      expect(res.ok()).toBe(true);
    }

    cursor = page.next_cursor;
  } while (cursor);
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
  await expect(nav.getByTestId("brand")).toHaveText("Fireside");
  await expect(nav.getByRole("link", { name: "最近对局" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "大厅", exact: true })).toHaveAttribute("aria-current", "page");
  const viewportWidth = page.viewportSize()!.width;

  for (const label of ["大厅", "工坊"]) {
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
  const label = avatar.getByTestId("avatar-char");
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

for (const viewport of viewports) {
  test(`Recent games load older pages on scroll and reveal scrollbars at ${String(viewport.width)}px`, async ({ page, request }) => {
    await page.setViewportSize(viewport);
    await page.emulateMedia({ reducedMotion: "reduce" });
    const errors = watchErrors(page, [/503 GET .*\/api\/v1\/games\?/]);
    const versionId = await sampleVersion(request);
    const olderActive = await createHumanGmGame(request, versionId, "较早的进行中对局");
    const current = await createHumanGmGame(request, versionId, "当前对局");

    for (let i = 0; i < 23; i++) {
      const id = await createHumanGmGame(request, versionId, `往事${String(i + 1)}`);
      expect((await request.post(`${API}/games/${id}/end`)).ok()).toBe(true);
    }

    const calls: URL[] = [];
    let failNextPage = true;
    await page.route(/\/api\/v1\/games\?/, async route => {
      calls.push(new URL(route.request().url()));

      if (failNextPage) {
        await route.fulfill({ status: 503, json: { code: "E_UNAVAILABLE", message: "Temporarily unavailable" } });
      } else await route.continue();
    });

    await page.goto("/");
    const menu = page.getByRole("navigation", { name: "最近对局" });
    const entries = menu.getByRole("link");
    const hero = page.locator("[data-testid='lobby-current'] [data-testid='lobby-hero']");
    await expect(hero.getByRole("link", { name: "继续这一局" })).toHaveAttribute("href", `/play/${current}`);
    await expect(page.getByTestId("page-header")).toContainText("2 局进行中");
    expect(calls).toEqual([]);

    if (viewport.width < 901) await menu.locator("summary").click();
    await expect(entries).toHaveCount(20);
    const body = viewport.width > 900 ? menu.getByTestId("panel-section-body") : menu.getByTestId("lobby-recent-list");
    const workspace = page.locator("#workspace");
    const transparent = "rgba(0, 0, 0, 0) rgba(0, 0, 0, 0)";
    await page.mouse.move(0, 0);
    await expect(body).toHaveCSS("scrollbar-color", transparent);
    await expect(workspace).toHaveCSS("scrollbar-color", transparent);
    const widthBefore = (await body.boundingBox())!.width;
    await body.hover();
    await expect(body).not.toHaveCSS("scrollbar-color", transparent);
    await expect(workspace).toHaveCSS("scrollbar-color", transparent);
    expect((await body.boundingBox())!.width).toBe(widthBefore);

    if (viewport.width > 900) {
      await hero.hover();
      await expect(workspace).not.toHaveCSS("scrollbar-color", transparent);
      await expect(body).toHaveCSS("scrollbar-color", transparent);
    }

    await body.hover();
    await page.mouse.wheel(0, 4000);
    await expect(menu.getByRole("alert")).toContainText("暂时无法读取更早的对局");
    await expect(entries).toHaveCount(20);
    expect(calls.every(url => url.searchParams.get("cursor") && url.searchParams.get("exclude_game_id") === current)).toBe(true);
    failNextPage = false;
    await menu.getByRole("button", { name: "重试加载" }).click();
    await expect(entries).toHaveCount(24);
    await expect(menu.getByRole("button", { name: "更多对局" })).toHaveCount(0);
    const hrefs = await entries.evaluateAll(links => links.map(link => link.getAttribute("href")));
    expect(new Set(hrefs).size).toBe(24);
    expect(hrefs).not.toContain(`/play/${current}`);
    expect(hrefs.at(-1)).toBe(`/play/${olderActive}`);

    await menu.getByRole("button", { name: "较早的进行中对局的操作" }).click();
    await page.getByRole("menuitem", { name: "删除这一局" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "确认删除" }).click();
    await expect(entries).toHaveCount(23);
    await expect(page.getByTestId("page-header")).toContainText("1 局进行中");
    await expect(menu.getByRole("link", { name: /较早的进行中对局/ })).toHaveCount(0);
    expect(errors).toEqual([]);
  });
}

test.afterEach(async ({ page, request }) => {
  await page.goto("about:blank");
  await clearGames(request);
});

test("The lobby features the latest active game and puts all other games in its recent menu @smoke", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);
  const lobby: { seats: { name: string; entity_id: string }[] } = await (await request.get(`${API}/module-versions/${versionId}/lobby`)).json();
  const player = lobby.seats.find(seat => seat.name === "马长顺")!;
  const current = await createHumanGmGame(request, versionId, "雪夜后院", player.entity_id);
  const older = await createHumanGmGame(request, versionId, "山中客栈");
  const ended = await createHumanGmGame(request, versionId, "渡口往事");

  // The latest update overall is an ended game. The featured active game was created first.
  expect((await request.post(`${API}/games/${current}/scene`, { data: { title: "灯下" } })).ok()).toBe(true);
  expect((await request.post(`${API}/games/${ended}/end`)).ok()).toBe(true);

  const hero = page.locator("[data-testid='lobby-current'] [data-testid='lobby-hero']");
  const menu = page.getByRole("navigation", { name: "最近对局" });
  const entries = menu.getByRole("link");
  const adventures = page.getByRole("region", { name: "全部冒险" });

  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "大厅", level: 1 })).toBeVisible();
    await expect(page.getByTestId("page-head-meta")).toHaveText("2 局进行中");
    await expect(hero).toHaveCount(1);
    await expect(hero.getByRole("link", { name: "继续这一局" })).toHaveAttribute("href", `/play/${current}`);
    await expect(hero.getByRole("img", { name: player.name }).locator("img")).toBeVisible();
    await expect(adventures.getByRole("article").first()).toBeVisible();
    await expect(page.locator("main [data-testid='procedural-seal'], main [data-testid='procedural-cover-spine']")).toHaveCount(0);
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
    await expect(entries.nth(0)).toHaveAccessibleName(/渡口往事.*已结束/);
    await expect(entries.nth(0)).toHaveAttribute("href", `/play/${ended}`);
    await expect(entries.nth(1)).toHaveAccessibleName(/山中客栈.*进行中/);
    await expect(entries.nth(1)).toHaveAttribute("href", `/play/${older}`);
    await entries.nth(1).focus();
    await expect(entries.nth(1)).toBeFocused();
  }

  await entries.nth(1).press("Enter");
  await expect(page).toHaveURL(new RegExp(`/play/${older}$`));
  await page.getByRole("link", { name: "返回大厅" }).click();
  await page.setViewportSize(viewports[0]);
  await menu.getByRole("link", { name: /渡口往事.*已结束/ }).click();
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
  const hero = page.getByTestId("lobby-hero");
  const adventures = page.getByRole("heading", { name: "全部冒险", level: 2 });

  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    await page.goto("/");
    await expect(adventures).toBeVisible();
    await expect(hero).toHaveCount(0);
    await expect(menu).toHaveCount(0);
  }

  const belfry: { module_version_id: string } = await (await request.post(`${API}/play/samples/sunken-belfry`)).json();
  const id = await createHumanGmGame(request, belfry.module_version_id, "雪夜残卷");
  await page.reload();
  await expect(hero).toContainText("雪夜残卷");
  await expectCenteredInitial(hero.getByRole("img", { name: "托林" }), "托");
  await expect(menu).toHaveCount(0);

  expect((await request.post(`${API}/games/${id}/end`)).ok()).toBe(true);

  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    await page.reload();
    await expect(adventures).toBeVisible();
    await expect(hero).toHaveCount(0);
    await expect(menu).toBeVisible();

    if (viewport.width === 390) await menu.locator("summary").click();
    await expect(menu.getByRole("link", { name: /雪夜残卷.*已结束/ })).toHaveAttribute("href", `/play/${id}`);
  }

  await page.goto(`/play/new/${versionId}`);
  await page.getByRole("link", { name: "返回大厅" }).click();
  await expect(page).toHaveURL(/\/$/);
});

test("Recent games stay within the featured card and preview a game on demand", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);
  const lobby: { seats: { name: string; entity_id: string }[] } = await (await request.get(`${API}/module-versions/${versionId}/lobby`)).json();
  const player = lobby.seats.find(seat => seat.name === "马长顺")!;
  const older: string[] = [];

  for (let i = 1; i <= 5; i++) {
    older.push(await createHumanGmGame(request, versionId, `往事${String(i)}`, player.entity_id));
  }

  const previewId = older[4];
  expect((await request.post(`${API}/games/${previewId}/scene`, { data: { title: "客栈门前" } })).ok()).toBe(true);
  expect((await request.post(`${API}/games/${previewId}/end`)).ok()).toBe(true);
  const current = await createHumanGmGame(request, versionId, "当前对局", player.entity_id);
  const requested: string[] = [];
  page.on("request", req => {
    if (older.some(id => new URL(req.url()).pathname === `${API}/games/${id}`)) requested.push(req.url());
  });

  const hero = page.locator("[data-testid='lobby-current'] [data-testid='lobby-hero']");
  const menu = page.getByRole("navigation", { name: "最近对局" });
  const entries = menu.getByRole("link");

  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    await expect(hero.getByRole("link", { name: "继续这一局" })).toHaveAttribute("href", `/play/${current}`);
    await expect(entries).toHaveCount(5);
    const heroBox = (await hero.boundingBox())!;
    const menuBox = (await menu.boundingBox())!;
    const headingBox = (await menu.getByRole("heading", { name: "最近对局" }).boundingBox())!;
    expect(Math.abs(menuBox.y - heroBox.y)).toBeLessThan(1);
    expect(Math.abs(headingBox.y - heroBox.y)).toBeLessThan(1);
    expect(Math.abs(menuBox.y + menuBox.height - heroBox.y - heroBox.height)).toBeLessThan(1);

    const body = menu.getByTestId("panel-section-body");
    expect(await body.evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true);
  }

  expect(requested).toEqual([]);
  const target = entries.first();
  await target.hover();
  await expect(target).toHaveCSS("text-decoration-line", "none");
  const preview = page.getByRole("tooltip");
  await expect(preview).toBeVisible();
  await expect(preview.getByRole("heading", { name: "往事5" })).toBeVisible();
  await expect(preview).toContainText("客栈门前");
  await expect(preview).toContainText("已结束");
  await expect(preview).toContainText(/\d+ 条记录/);
  await expect(preview.getByRole("img", { name: "马长顺" })).toBeVisible();
  expect(requested.length).toBeGreaterThan(0);
  expect(requested.every(url => url.endsWith(`/games/${previewId}`))).toBe(true);
  await preview.hover();
  await page.keyboard.press("Escape");
  await expect(preview).toBeHidden();

  const more = menu.getByRole("button", { name: "往事5的操作" });
  await more.hover();
  await expect(more).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  await expect(more).toHaveCSS("box-shadow", "none");
  await more.click();
  await expect(page.getByRole("menuitem", { name: "删除这一局" })).toBeVisible();
  await expect(preview).toBeHidden();
  await page.keyboard.press("Escape");

  await target.focus();
  await expect(preview).toBeVisible();
  await menu.getByTestId("panel-section-body").evaluate(el => { el.scrollTop = el.scrollHeight; });
  await page.keyboard.press("Escape");
  await expect(preview).toBeHidden();
  await menu.getByTestId("panel-section-body").evaluate(el => { el.scrollTop = 0; });
  await entries.last().focus();
  await expect(entries.last()).toBeInViewport();
  await expect(page.getByRole("tooltip")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.setViewportSize({ width: 900, height: 900 });
  await page.goto("/");
  await menu.locator("summary").click();
  await target.hover();
  await expect(preview.getByRole("img", { name: "马长顺" })).toBeVisible();
  expect((await preview.boundingBox())!.width).toBeLessThanOrEqual(360);
  await page.keyboard.press("Escape");
  await entries.last().focus();
  await expect(entries.last()).toBeInViewport();
  await expect(page.getByRole("tooltip")).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`/play/${older[0]}$`));
  expect(errors).toEqual([]);
});
