import { expect, test } from "@playwright/test";

test("story shell replaces the library without shifting its fixed brand and navigation", async ({ page, request }, testInfo) => {
  const response = await request.post("/api/v1/samples/gray-harbor/install?fresh=true");
  const ids = await response.json() as { channel_id: string };
  await page.goto("/");
  const brand = page.locator(".shell-brand");
  const libraryHeight = await brand.evaluate(element => element.getBoundingClientRect().height);
  await page.evaluate(id => { history.pushState(null, "", `/channels/${id}`); dispatchEvent(new PopStateEvent("popstate")); }, ids.channel_id);
  await expect(page.locator(".brand-story.is-current")).toContainText("长夜的信");
  if (testInfo.project.name === "desktop") {
    await page.waitForTimeout(180);
    const outgoing = await page.locator(".brand-library").evaluate(element => Number(getComputedStyle(element).opacity));
    expect(outgoing).toBeGreaterThan(0);
    expect(outgoing).toBeLessThan(1);
  }
  await expect(page).toHaveTitle("长夜的信 · 舞台 · Fireside");
  expect(await brand.evaluate(element => element.getBoundingClientRect().height)).toBe(libraryHeight);
  await expect(page.locator(".channel-topbar, .channel-nav, .role-view-banner")).toHaveCount(0);
  if (testInfo.project.name === "desktop") {
    await expect(page.locator(".agent-orb-root")).toHaveCount(0);
    for (const [width, height] of [[1440, 900], [1100, 800], [390, 844]]) {
      await page.setViewportSize({ width, height });
      if (width === 390) await page.getByRole("button", { name: "打开导航" }).click();
      await page.screenshot({ animations: "disabled", path: testInfo.outputPath(`shell-${width}.png`) });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await expect(page.getByRole("navigation", { name: "剧本导航" })).toBeVisible();
      await expect(page.getByRole("navigation", { name: "幕目录" })).toBeVisible();
      if (width === 390) await page.keyboard.press("Escape");
    }
  }
});
