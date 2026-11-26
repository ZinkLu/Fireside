import { expect, test } from "@playwright/test";
import { API, closePanel, openGame, openPanel, sampleVersion } from "./helpers";

const viewports = [
  { width: 1440, height: 900 },
  { width: 1100, height: 900 },
  { width: 390, height: 844 },
];

for (const viewport of viewports) {
  test(`Table materials and compact rolls fit ${viewport.width}px with reduced motion`, async ({ page, request }, testInfo) => {
    await page.setViewportSize(viewport);
    const versionId = await sampleVersion(request);
    const url = await openGame(page, versionId, { GM: "me" });
    const gameId = url.split("/").at(-1)!;

    const roll = async (index: number) => {
      const response = await request.post(`${API}/games/${gameId}/gm-rolls`, { data: {
        group: "main", actor: "守灯人", formula: "1d20", reason: `三宽度检定 ${String(index)}`, target: 13, secret: false, client_key: `layout-${String(viewport.width)}-${String(index)}`,
      } });

      expect(response.ok()).toBe(true);
    };

    await roll(1);
    const cards = page.locator(".fs-roll--card");
    await expect(cards.filter({ hasText: "三宽度检定 1" })).toBeVisible();

    const sheetButton = page.getByRole("button", { name: /^座位/ }).first();

    if (await sheetButton.isVisible()) await sheetButton.click();
    else await openPanel(page, "座位");
    const name = page.locator(".table-seat").filter({ hasText: "柳残阳" }).locator(".fs-seat-card__name strong");
    await expect(name).toBeVisible();
    await expect(name).toHaveCSS("white-space", "nowrap");
    expect((await name.boundingBox())?.height).toBeLessThanOrEqual(24);
    await closePanel(page);

    const firstCard = cards.filter({ hasText: "三宽度检定 1" });
    const bounds = await firstCard.boundingBox();
    expect(bounds?.x).toBeGreaterThanOrEqual(0);
    expect((bounds?.x ?? 0) + (bounds?.width ?? 0)).toBeLessThanOrEqual(viewport.width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await expect(page.locator(".table-layout .fs-btn--primary")).toHaveCount(1);

    await page.emulateMedia({ reducedMotion: "reduce" });
    await roll(2);
    const reducedCard = cards.filter({ hasText: "三宽度检定 2" });
    await expect(reducedCard).toHaveClass(/is-settled/);
    const canvas = reducedCard.locator("canvas").first();
    expect((await canvas.boundingBox())?.width).toBe(50);
    await expect(reducedCard).toHaveCSS("animation-duration", "0s");
    await page.screenshot({ path: testInfo.outputPath(`table-${String(viewport.width)}.png`), fullPage: true });
  });
}
