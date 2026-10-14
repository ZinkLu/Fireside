import { expect, test, type Page, type APIRequestContext } from "@playwright/test";
import { DEFAULT_THEME, storyChromeSpec, themeVariables, type ThemeSpec } from "../packages/theme/src/index";

const API = "/api/v1";
async function story(request: APIRequestContext, spec: ThemeSpec) {
  const sample = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  const ids = await sample.json() as { channel_id: string; act_id: string };
  const current = await (await request.get(`${API}/channels/${ids.channel_id}/theme`)).json() as { revision: number };
  const save = await request.put(`${API}/channels/${ids.channel_id}/theme`, { data: { name: "过渡验收", spec, expected_revision: current.revision } });
  expect(save.ok()).toBeTruthy();
  return ids;
}
const blue: ThemeSpec = { ...DEFAULT_THEME, light: { ...DEFAULT_THEME.light, accent: "#224488", background: "#e8eefb" }, typography: "sans", radius: "round", density: "compact", background: { ...DEFAULT_THEME.background, kind: "pattern", pattern: "grain", color: "#8899ff", opacity: 1 } };
const red: ThemeSpec = { ...DEFAULT_THEME, light: { ...DEFAULT_THEME.light, accent: "#8b253b", background: "#fbe8ee" }, background: { ...DEFAULT_THEME.background, kind: "gradient", color: "#ffccee", secondary: "#ddccff", opacity: 1 } };
const token = (page: Page, name = "--fs-color-accent") => page.evaluate(key => getComputedStyle(document.documentElement).getPropertyValue(key).trim(), name);
const rgb = (hex: string) => `rgb(${[1, 3, 5].map(offset => parseInt(hex.slice(offset, offset + 2), 16)).join(", ")})`;
async function navigate(page: Page, path: string) {
  // Same-document history navigation exercises route handoff without a document reload.
  await page.evaluate(url => { history.pushState(null, "", url); dispatchEvent(new PopStateEvent("popstate")); }, path);
}
async function stable(page: Page, spec: ThemeSpec) {
  await expect.poll(() => token(page)).toBe(rgb(themeVariables(storyChromeSpec(spec))["--fs-color-accent"]));
}

test("story colors interpolate at the root, backgrounds blend, and controls retain their geometry", async ({ page, request }, testInfo) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "no-preference" });
  const first = await story(request, blue);
  const second = await story(request, red);
  await page.goto("/");
  await stable(page, DEFAULT_THEME);
  const sizes = await page.evaluate(() => ["--fs-control-height", "--fs-space-4", "--fs-radius-md"].map(key => getComputedStyle(document.documentElement).getPropertyValue(key)));
  const defaultAccent = await token(page);
  await navigate(page, `/channels/${first.channel_id}`);
  await expect.poll(() => page.evaluate(() => document.documentElement.style.getPropertyValue("--fs-color-accent"))).toBe(themeVariables(storyChromeSpec(blue))["--fs-color-accent"]);
  await page.waitForTimeout(150);
  const midway = await token(page);
  expect(midway).not.toBe(defaultAccent);
  expect(midway).not.toBe(rgb(themeVariables(storyChromeSpec(blue))["--fs-color-accent"]));
  const grain = await token(page, "--fs-background-grain");
  expect(grain).toMatch(/^rgba\(/);
  await stable(page, blue);
  expect(await page.evaluate(() => ["--fs-control-height", "--fs-space-4", "--fs-radius-md"].map(key => getComputedStyle(document.documentElement).getPropertyValue(key)))).toEqual(sizes);
  await expect(page.locator(".script-paper")).toHaveCSS("--fs-control-height", "34px");

  // Hold the next theme response: the previous story must remain visible during the gap.
  await page.route(`**${API}/channels/${second.channel_id}/theme`, async route => {
    await new Promise(resolve => setTimeout(resolve, 400));
    await route.continue();
  });
  await navigate(page, `/channels/${second.channel_id}`);
  await page.waitForTimeout(150);
  expect(await token(page)).toBe(rgb(themeVariables(storyChromeSpec(blue))["--fs-color-accent"]));
  const samples = await page.evaluate(async () => {
    const colors: string[] = [];
    const start = performance.now();
    while (performance.now() - start < 1100) {
      colors.push(getComputedStyle(document.documentElement).getPropertyValue("--fs-color-accent").trim());
      await new Promise(requestAnimationFrame);
    }
    return colors;
  });
  expect(samples).not.toContain(defaultAccent);
  await stable(page, red);
  if (testInfo.project.name === "desktop") for (const [width, height] of [[1440, 900], [1100, 800], [390, 844]]) {
    await page.setViewportSize({ width, height });
    await page.screenshot({ animations: "disabled", path: testInfo.outputPath(`theme-${width}.png`) });
  }
  await navigate(page, "/");
  await stable(page, DEFAULT_THEME);
});

test("reduced motion applies a story palette immediately", async ({ page, request }) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  const ids = await story(request, blue);
  await page.goto("/");
  await navigate(page, `/channels/${ids.channel_id}`);
  await stable(page, blue);
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).transitionDuration)).toBe("0s");
});
