import { expect, test } from "@playwright/test";
import { API, awaitFloor, openGame, readToLatest, sampleVersion } from "./helpers";

const REDUCED = { reducedMotion: "reduce" } as const;

test.afterEach(async ({ page, request }) => {
  const gameId = /\/play\/(gam_[^/]+)$/u.exec(page.url())?.[1];

  if (!gameId) return;

  await request.delete(`${API}/games/${gameId}`);
});

test("Lobby adventure covers keep their themed gradient and bounded grain @smoke", async ({ page, request }) => {
  expect((await request.post(`${API}/play/samples/sunken-belfry`)).ok()).toBe(true);
  await page.goto("/");

  const card = page.getByTestId("module-card").filter({ hasText: "沉钟礼拜堂" }).first();
  const cover = card.getByTestId("procedural-cover");
  await expect(cover).toBeVisible();
  await expect(page.locator("[data-testid='module-card'] [data-testid='procedural-seal'], [data-testid='module-card'] [data-testid='procedural-cover-spine']")).toHaveCount(0);
  await expect(cover.locator("img")).toHaveCount(0);
  await expect(cover.locator("feTurbulence")).toHaveCount(1);
  await expect(cover.getByTestId("procedural-texture")).toHaveCSS("opacity", "0.025");

  const palette = await cover.evaluate((element) => {
    const style = getComputedStyle(element);
    const scope = element.closest("[data-module-theme]");
    const scopeStyle = scope ? getComputedStyle(scope) : style;

    return {
      accent: style.getPropertyValue("--cover-accent").trim(),
      scopedAccent: scopeStyle.getPropertyValue("--accent").trim(),
      fire: style.getPropertyValue("--cover-fire").trim(),
      scopedFire: scopeStyle.getPropertyValue("--fire").trim(),
      filterBox: element.querySelector("filter")?.getAttribute("width"),
    };
  });

  expect(palette.accent).toBe(palette.scopedAccent);
  expect(palette.fire).toBe(palette.scopedFire);
  expect(palette.filterBox).toBe("100%");

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(cover).toBeVisible();
  expect(await card.evaluate((element) => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
});

test("Reduced motion keeps hearth and GM waiting static and skips the launch curtain", async ({ page, request }) => {
  await page.emulateMedia(REDUCED);
  const versionId = await sampleVersion(request);

  const url = await openGame(page, versionId, { "方小满": "me" });
  await expect(page.getByTestId("launch-curtain")).toHaveCount(0);
  const gameId = url.split("/").at(-1) ?? "";
  // Read the AI opening first so only the mocked GM work below is live on return.
  await awaitFloor(request, gameId, "方小满");
  await readToLatest(page, gameId);

  await page.goto("/");
  await expect(page.getByTestId("procedural-cover-hearth").first()).toHaveCSS("animation-name", "none");

  await page.route(`**/api/v1/games/${gameId}`, async (route) => {
    const response = await route.fetch();
    const game: { seats: { id: string; role: string }[] } = await response.json();
    const gm = game.seats.find((seat) => seat.role === "gm");

    await route.fulfill({
      response,
      json: {
        ...game,
        busy: true,
        working_seat_id: gm?.id ?? null,
        working_phase: "narrating",
        scene_title: "雪夜大堂",
        scene_time: "雪夜 · 三更",
      },
    });
  });
  await page.goto(url);

  // Live working frames may still name backstage preparation; every GM waiting cue stays static.
  const waiting = page.getByRole("status").filter({ hasText: /GM 正在(铺陈|构思|幕后准备)/ });
  await expect(waiting).toBeVisible();
  await expect(waiting.locator("[data-icon='quill']")).toHaveCSS("animation-name", "none");
  await expect(waiting.getByTestId("thinking-rule")).toHaveCSS("animation-name", "none");
  await expect(waiting.locator("[data-testid='thinking-dots'] i").first()).toHaveCSS("animation-name", "none");

  await expect(page.getByTestId("scene-meta")).toHaveText("雪夜 · 三更");
});

test("Normal motion expands one themed fire ring before entering the table", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  await page.goto(`/play/new/${versionId}#seats`);
  await page.getByRole("button", { name: "开始这一局" }).click();

  const fire = page.getByTestId("launch-curtain-fire");
  await expect(fire).toBeVisible();
  await expect(fire).toHaveCSS("animation-name", "fs-curtain-fire-expand");
  await page.waitForURL(/\/play\/gam_/);
  await expect(page.getByTestId("launch-curtain")).toHaveCount(0);

  await page.getByRole("button", { name: "牌桌选项" }).click();
  await page.getByRole("region", { name: "切换全局主题色" }).getByRole("button", { name: "赤红夜城", exact: true }).click();
  await expect(page.getByTestId("table-layout")).toHaveAttribute("data-module-theme", "cyberpunk-red");
});
