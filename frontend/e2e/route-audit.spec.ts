import { writeFile } from "node:fs/promises";
import { expect, test, type Page, type TestInfo } from "@playwright/test";

const API = "/api/v1";
const WIDTHS = [[1440, 900], [1100, 800], [390, 844]];
async function capture(page: Page, testInfo: TestInfo, name: string) {
  for (const [width, height] of WIDTHS) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => scrollTo(0, 0));
    await page.waitForTimeout(300);
    await page.screenshot({ path: testInfo.outputPath(`${name}-${width}.png`), animations: "disabled" });
    const metrics = await page.locator("main").evaluate(element => {
      const rect = (node: Element | null) => node ? { top: node.getBoundingClientRect().top, height: node.getBoundingClientRect().height } : null;
      const content = [...element.children].find(child => !child.matches("h1,header,.page-description") && child.getBoundingClientRect().height > 40);
      const header = element.querySelector(".page-header");
      return { pageWidth: document.documentElement.scrollWidth, viewport: innerWidth, heading: rect(element.querySelector("h1")), content: rect(content ?? null), headerAction: rect(header?.querySelector(":scope > a, :scope > button, :scope > .fs-select") ?? null) };
    });
    expect.soft(metrics.pageWidth, `${name} at ${String(width)}px must not overflow`).toBeLessThanOrEqual(width);
    if (name.startsWith("story-") && metrics.content) expect.soft(metrics.content.top, `${name} content starts in the first half`).toBeLessThanOrEqual(width === 390 ? height / 2 : 200);
    if (metrics.headerAction && metrics.heading) expect.soft(metrics.headerAction.top, `${name} heading actions share one row`).toBeLessThan(metrics.heading.top + metrics.heading.height);
    if (name === "story-traces" || name === "story-compare" || name === "stage-empty") {
      const visibleContent = page.locator(name === "story-traces" ? ".trace-list .review-item" : name === "story-compare" ? ".compare-heads" : ".script-paper-empty h2").first();
      expect.soft((await visibleContent.boundingBox())!.y).toBeLessThanOrEqual(width === 390 ? height / 2 : 300);
    }
    if (name === "home" && width > 760) {
      await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight));
      const lastRow = await page.locator(".library-documents > :last-child").boundingBox();
      const orb = await page.locator(".agent-orb-root.is-floating").boundingBox();
      expect.soft(lastRow!.y + lastRow!.height).toBeLessThanOrEqual(orb!.y);
      await page.evaluate(() => scrollTo(0, 0));
    }
    await writeFile(testInfo.outputPath(`${name}-${width}.json`), JSON.stringify(metrics));
  }
}

test("every route in the UI audit has readable content at three widths", async ({ page, request }, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "The audit explicitly visits all three widths.");
  test.setTimeout(180_000);
  const installed = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  const ids = await installed.json() as { channel_id: string; world_id: string; branch_id: string; act_id: string };
  const seats = await (await request.get(`${API}/channels/${ids.channel_id}/seats`)).json() as { id: string; role: string }[];
  expect((await request.post(`${API}/acts/${ids.act_id}/runs`, { data: {} })).ok()).toBeTruthy();
  await expect.poll(async () => Boolean((await (await request.get(`${API}/acts/${ids.act_id}`)).json()).record.summary)).toBe(true);
  expect((await request.post(`${API}/acts/${ids.act_id}/commit`)).ok()).toBeTruthy();
  const fork = await request.post(`${API}/channels/${ids.channel_id}/branches`, { data: { from_act_id: ids.act_id, name: "另一种选择" } });
  expect(fork.status()).toBe(201);
  const branch = (await fork.json()).id as string;
  const published = await request.post(`${API}/works`, { data: { kind: "script", title: "灰港公开剧本", branch_id: ids.branch_id, to_act_id: ids.act_id } });
  expect(published.status()).toBe(201);
  const publication = await published.json() as { work: { id: string }; version: { id: string } };
  const invited = await request.post(`${API}/channels/${ids.channel_id}/invites`, { data: { seat_id: seats.find(seat => seat.role === "character")!.id } });
  const joinPath = new URL((await invited.json()).url as string, "http://localhost").pathname;
  const story = `/channels/${ids.channel_id}`;
  const routes = [
    ["home", "/"], ["world", `/worlds/${ids.world_id}`], ["assistant", `/assistant?world=${ids.world_id}`],
    ["world-export", `/worlds/${ids.world_id}/export`], ["story-stage", story], ["story-lines", `${story}/lines`],
    ["story-compare", `${story}/compare?a=${ids.branch_id}&b=${branch}`], ["story-world", `${story}/world`],
    ["story-insights", `${story}/insights`], ["story-traces", `${story}/traces`], ["story-export", `${story}/export`],
    ["story-settings", `${story}/settings`], ["settings", "/settings"], ["import", "/import"],
    ["theatre", `/theatre/${ids.channel_id}`], ["join", joinPath], ["works", "/works"],
    ["work", `/works/${publication.work.id}`], ["work-version", `/work-versions/${publication.version.id}`], ["not-found", "/missing-audit-page"],
  ];
  const errors: string[] = [];
  page.on("pageerror", error => { errors.push(error.message); });
  for (const [name, path] of routes) await test.step(name, async () => {
    await page.goto(path);
    await expect(page.locator("main h1").first()).toBeAttached();
    await expect(page.locator("main .query-loading")).toHaveCount(0);
    await capture(page, testInfo, name);
  });
  expect(errors).toEqual([]);
});

test("stage empty, draft, running, failed and waiting states are reviewed at three widths", async ({ page, request }, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "The audit explicitly visits all three widths.");
  test.setTimeout(120_000);
  const ids = await (await request.post(`${API}/samples/gray-harbor/install?fresh=true`)).json() as { channel_id: string; act_id: string; branch_id: string };
  try {
    await page.goto(`/channels/${ids.channel_id}`);
    await expect(page.getByRole("button", { name: /^继续推演/ })).toBeVisible();
    await capture(page, testInfo, "stage-draft");
    await request.post("/__test/control", { data: { latency_ms: 4000 } });
    const running = await request.post(`${API}/acts/${ids.act_id}/runs`, { data: {} });
    const run = await running.json() as { id: string };
    await expect(page.getByRole("button", { name: "停止推演", exact: true })).toBeVisible();
    await capture(page, testInfo, "stage-running");
    await request.post(`${API}/runs/${run.id}/cancel`);
    await expect(page.getByRole("button", { name: /^继续推演/ })).toBeVisible();
    await request.post("/__test/control", { data: { fail_on_call: [1] } });
    await page.getByRole("button", { name: /^继续推演/ }).click();
    await expect(page.getByText("上次推演失败，可以重试。", { exact: true })).toBeVisible();
    await capture(page, testInfo, "stage-failed");
    await request.post("/__test/control", { data: {} });
    await page.goto(`/theatre/${ids.channel_id}`);
    await page.getByRole("button", { name: "使用此角色", exact: true }).first().click();
    await expect(page.locator(".hand-tray")).toBeVisible();
    const waiting = await request.post(`${API}/acts/${ids.act_id}/runs`, { data: {} });
    const waitingRun = await waiting.json() as { id: string };
    await expect(page.getByRole("textbox", { name: "台词", exact: true })).toBeVisible();
    await capture(page, testInfo, "theatre-human-turn");
    // A separate tab stays in author scope and sees the waiting state of the same run.
    const author = await page.context().newPage();
    await author.goto(`/channels/${ids.channel_id}`);
    await expect(author.locator(".dock-status")).toContainText("等待");
    await capture(author, testInfo, "stage-waiting");
    await request.post(`${API}/runs/${waitingRun.id}/cancel`);
    await expect(author.getByRole("button", { name: /^继续推演/ })).toBeVisible();
    expect((await request.delete(`${API}/acts/${ids.act_id}`)).ok()).toBeTruthy();
    await author.reload();
    await expect(author.getByRole("textbox", { name: "本幕方向", exact: true })).toBeFocused();
    await capture(author, testInfo, "stage-empty");
    await author.close();
  } finally { await request.post("/__test/control", { data: {} }); }
});
