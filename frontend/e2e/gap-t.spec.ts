import { expect, test } from "@playwright/test";
import { API, openGame, sampleVersion } from "./helpers";

const REDUCED = { reducedMotion: "reduce" } as const;

test.afterEach(async ({ page, request }) => {
  const gameId = /\/play\/(gam_[^/]+)$/u.exec(page.url())?.[1];

  if (!gameId) return;

  await request.delete(`${API}/games/${gameId}`);
});

test("Lobby adventure covers keep their themed gradient and bounded grain @smoke", async ({ page, request }) => {
  await sampleVersion(request);
  await page.goto("/");

  const card = page.locator(".fs-module-card").filter({ hasText: "春风亭·雪夜刀" }).first();
  const cover = card.locator(".fs-procedural-cover");
  await expect(cover).toBeVisible();
  await expect(page.locator(".fs-module-card .fs-procedural-seal, .fs-module-card .fs-procedural-cover__spine")).toHaveCount(0);
  await expect(cover.locator("img")).toHaveCount(0);
  await expect(cover.locator("feTurbulence")).toHaveCount(1);
  await expect(cover.locator(".fs-procedural-texture")).toHaveCSS("opacity", "0.025");

  const palette = await cover.evaluate((element) => {
    const style = getComputedStyle(element);
    const scope = element.closest("[data-module-theme]");
    const scopeStyle = scope ? getComputedStyle(scope) : style;

    return {
      accent: style.getPropertyValue("--gap-t-cover-accent").trim(),
      scopedAccent: scopeStyle.getPropertyValue("--accent").trim(),
      fire: style.getPropertyValue("--gap-t-cover-fire").trim(),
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

  const url = await openGame(page, versionId, { "白小楼": "me" });
  await expect(page.locator(".fs-launch-curtain")).toHaveCount(0);
  const gameId = url.split("/").at(-1) ?? "";

  await page.goto("/");
  await expect(page.locator(".fs-procedural-cover__hearth").first()).toHaveCSS("animation-name", "none");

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
        scene_title: "雪夜大堂",
        scene_time: "雪夜 · 三更",
      },
    });
  });
  await page.goto(url);

  const waiting = page.getByRole("status").filter({ hasText: "GM 正在铺陈…" });
  await expect(waiting).toBeVisible();
  await expect(waiting.locator(".gap-t-thinking__quill")).toHaveCSS("animation-name", "none");
  await expect(waiting.locator(".gap-t-thinking__line")).toHaveCSS("animation-name", "none");
  await expect(waiting.locator(".fs-thinking__dots i").first()).toHaveCSS("animation-name", "none");

  await expect(page.locator(".gap-t-scene-time")).toBeVisible();
  await expect(page.locator(".gap-t-scene-time__label")).toHaveText("雪夜 · 三更");
});

test("Normal motion expands one themed fire ring before entering the table", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  await page.goto(`/play/new/${versionId}`);
  await page.getByRole("button", { name: "开始这一局" }).click();

  const fire = page.locator(".fs-launch-curtain__fire");
  await expect(fire).toBeVisible();
  await expect(fire).toHaveCSS("animation-name", "fs-curtain-fire-expand");
  await page.waitForURL(/\/play\/gam_/);
  await expect(page.locator(".fs-launch-curtain")).toHaveCount(0);

  await page.locator(".fs-topbar__theme-btn").click();
  await page.locator(".fs-theme-popover").getByRole("button", { name: "赤红夜城", exact: true }).click();
  await expect(page.locator(".table-layout")).toHaveAttribute("data-module-theme", "cyberpunk-red");
});
