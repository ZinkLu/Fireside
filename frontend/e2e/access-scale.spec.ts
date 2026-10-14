import { writeFile } from "node:fs/promises";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { DEFAULT_THEME, storyChromeSpec, themeVariables } from "../packages/theme/src/index";

const API = "/api/v1";
interface SampleIds { world_id: string; channel_id: string; branch_id: string; act_id: string }
interface Seat { id: string; entity_id: string; role: string; entity?: { name: string } }
interface Invite { url: string; invite: { id: string } }
interface Event { id: string; seq: number }

async function sample(request: APIRequestContext): Promise<SampleIds> {
  const response = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  expect(response.status()).toBe(201);
  return response.json();
}

async function characterSeats(request: APIRequestContext, channel: string): Promise<Seat[]> {
  const response = await request.get(`${API}/channels/${channel}/seats`);
  expect(response.ok()).toBeTruthy();
  return (await response.json() as Seat[]).filter((seat) => seat.role === "character");
}

async function invitation(request: APIRequestContext, channel: string, seat: string): Promise<Invite> {
  const response = await request.post(`${API}/channels/${channel}/invites`, { data: { seat_id: seat } });
  expect(response.status()).toBe(201);
  return response.json();
}

async function join(page: Page, invite: Invite) {
  await page.goto(new URL(invite.url, "http://localhost").pathname);
  await page.getByRole("textbox", { name: "你的昵称" }).fill("验收访客");
  await page.getByRole("button", { name: "接受邀请并进入剧场", exact: true }).click();
  await expect(page.locator(".hand-tray")).toBeVisible();
}

async function append(request: APIRequestContext, act: string, text: string): Promise<Event> {
  const response = await request.post(`${API}/acts/${act}/narration`, { data: { text } });
  expect(response.status()).toBe(201);
  return response.json();
}

test("5000 real events mount a bounded manuscript and retain manual scroll before following live text", async ({ page, request }, testInfo) => {
  test.setTimeout(180_000);
  const ids = await sample(request);
  const marker = (index: number) => `规模记录 ${String(index).padStart(5, "0")}`;
  const seedStart = performance.now();
  const eventIds: string[] = [];
  // API writes exercise the normal transaction, sequence allocation and persisted screen.
  for (let batch = 0; batch < 5000; batch += 8) {
    const events = await Promise.all(Array.from({ length: Math.min(8, 5000 - batch) }, (_unused, offset) => {
      const index = batch + offset;
      return append(request, ids.act_id, `${marker(index)}。${"人物核对港口记录，保存本幕的公开事实。".repeat(index % 100 === 0 ? 80 : 4)}`);
    }));
    eventIds.push(...events.map((event) => event.id));
  }
  const seedMs = performance.now() - seedStart;
  const persisted = await request.get(`${API}/channels/${ids.channel_id}/screen?limit_acts=6`);
  expect(persisted.ok()).toBeTruthy();
  const screen = await persisted.json() as { acts: { act: { id: string }; events: Event[] }[] };
  const records = screen.acts.find((block) => block.act.id === ids.act_id)!.events;
  expect(records.length).toBeGreaterThanOrEqual(5000);
  expect(new Set(records.map((event) => event.id)).size).toBe(records.length);
  expect(new Set(eventIds).size).toBe(5000);

  const errors: string[] = [];
  page.on("pageerror", (error) => { errors.push(error.message); });
  await page.addInitScript(() => {
    const metrics = globalThis as unknown as { manuscriptFirstRenderMs?: number };
    const observer = new MutationObserver(() => {
      const paper = document.querySelector(".script-event-window");
      if (paper?.textContent?.includes("规模记录 04999")) {
        metrics.manuscriptFirstRenderMs = performance.now();
        observer.disconnect();
      }
    });
    observer.observe(document, { childList: true, subtree: true });
  });
  await page.goto(`/channels/${ids.channel_id}?branch=${ids.branch_id}`);
  const window = page.getByRole("region", { name: "本幕演出内容", exact: true });
  await expect(window).toBeVisible();
  await expect(window.getByText(/规模记录 04999/)).toBeVisible();
  const initialLoadMs = await page.evaluate(() => (globalThis as unknown as { manuscriptFirstRenderMs: number }).manuscriptFirstRenderMs);
  expect(initialLoadMs).toBeLessThan(1500);
  const initialMounted = await window.locator(".script-virtual-row").count();
  expect(initialMounted).toBeLessThanOrEqual(40);
  const initialElements = await window.locator("*").count();
  expect(initialElements).toBeLessThan(300);

  // Record the same inherited property transition used by Theme on a fully loaded real manuscript.
  await page.emulateMedia({ reducedMotion: "no-preference", colorScheme: "light" });
  await page.waitForTimeout(800);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Tracing.start", { categories: "devtools.timeline,blink.user_timing", transferMode: "ReturnAsStream" });
  const themeMetrics = await page.evaluate(async variables => {
    const root = document.documentElement;
    const saved = root.getAttribute("style");
    getComputedStyle(root).getPropertyValue("--fs-color-accent");
    performance.mark("story-theme-start");
    for (const [key, value] of Object.entries(variables)) root.style.setProperty(key, value);
    const frames: number[] = [];
    await new Promise<void>(resolve => {
      const frame = (time: number) => {
        frames.push(time);
        if (time - frames[0] < 700) requestAnimationFrame(frame);
        else resolve();
      };
      requestAnimationFrame(frame);
    });
    performance.mark("story-theme-end");
    performance.measure("story-theme-5000-events", "story-theme-start", "story-theme-end");
    const intervals = frames.slice(1).map((time, index) => time - frames[index]).sort((a, b) => a - b);
    const metrics = { fps: 1000 * (frames.length - 1) / (frames.at(-1)! - frames[0]), p95FrameMs: intervals[Math.ceil(intervals.length * .95) - 1], maxFrameMs: intervals.at(-1), frames };
    if (saved === null) root.removeAttribute("style"); else root.setAttribute("style", saved);
    return metrics;
  }, themeVariables(storyChromeSpec({ ...DEFAULT_THEME, light: { ...DEFAULT_THEME.light, accent: "#224488", background: "#e8eefb", surface: "#eaf0ff" }, background: { ...DEFAULT_THEME.background, kind: "pattern", pattern: "grain", color: "#8899ff", opacity: 1 } })));
  const finished = new Promise<{ stream: string }>(resolve => cdp.once("Tracing.tracingComplete", resolve));
  await cdp.send("Tracing.end");
  const { stream } = await finished;
  const chunks: Buffer[] = [];
  for (;;) {
    const part = await cdp.send("IO.read", { handle: stream });
    chunks.push(Buffer.from(part.data, part.base64Encoded ? "base64" : "utf8"));
    if (part.eof) break;
  }
  await cdp.send("IO.close", { handle: stream });
  await cdp.detach();
  const tracePath = testInfo.outputPath("theme-performance-trace.json");
  const metricsPath = testInfo.outputPath("theme-performance-metrics.json");
  await writeFile(tracePath, Buffer.concat(chunks));
  await writeFile(metricsPath, JSON.stringify(themeMetrics));
  await testInfo.attach("theme-performance-trace", { path: tracePath, contentType: "application/json" });
  await testInfo.attach("theme-performance-metrics", { path: metricsPath, contentType: "application/json" });
  expect(themeMetrics.fps).toBeGreaterThanOrEqual(30);
  expect(themeMetrics.p95FrameMs).toBeLessThanOrEqual(34);
  await page.waitForTimeout(800);

  const scrollMeasurements = await window.evaluate(async (element) => {
    const samples: { fraction: number; domCommitMs: number; frameIntervalMs: number; mounted: number; elements: number; scrollTop: number; maxScroll: number }[] = [];
    for (const fraction of [0, .5, 1, .2, .8, .4, .9, .1, .6, 1]) {
      const domCommitMs = await new Promise<number>((resolve, reject) => {
        let eventStarted: number | undefined;
        const timer = setTimeout(() => { observer.disconnect(); reject(new Error("Scroll did not update the rendered event window")); }, 1000);
        const observer = new MutationObserver(() => {
          if (eventStarted === undefined) return;
          clearTimeout(timer); observer.disconnect(); resolve(performance.now() - eventStarted);
        });
        observer.observe(element, { childList: true, subtree: true, attributes: true });
        element.addEventListener("scroll", () => { eventStarted = performance.now(); }, { capture: true, once: true });
        element.scrollTop = (element.scrollHeight - element.clientHeight) * fraction;
      });
      const frameIntervalMs = await new Promise<number>((resolve) => requestAnimationFrame((first) => requestAnimationFrame((second) => resolve(second - first))));
      samples.push({ fraction, domCommitMs, frameIntervalMs, mounted: element.querySelectorAll(".script-virtual-row").length, elements: element.querySelectorAll("*").length, scrollTop: element.scrollTop, maxScroll: element.scrollHeight - element.clientHeight });
    }
    return samples;
  });
  for (const result of scrollMeasurements) {
    expect(result.mounted, `${result.fraction} mount count`).toBeLessThanOrEqual(40);
    expect(result.elements, `${result.fraction} all manuscript elements`).toBeLessThan(300);
    expect(result.mounted, `${result.fraction} has readable rows`).toBeGreaterThan(0);
  }
  const durations = scrollMeasurements.map((measurement) => measurement.domCommitMs).sort((a, b) => a - b);
  const scrollP95Ms = durations[Math.ceil(durations.length * .95) - 1];
  expect(scrollP95Ms).toBeLessThanOrEqual(16);
  await window.evaluate((element) => { element.scrollTop = 0; });
  await expect(window.getByText(/规模记录 00000/)).toBeVisible();
  await expect(page.getByRole("button", { name: "回到最新内容", exact: true })).toBeVisible();
  const beforeLive = await window.evaluate((element) => element.scrollTop);
  const liveStart = performance.now();
  await append(request, ids.act_id, "LIVE_AFTER_5000");
  await expect(page.locator(".script-paper .script-live-status")).toContainText(String(records.length + 1));
  const bufferedLiveMs = performance.now() - liveStart;
  expect(await window.evaluate((element) => element.scrollTop)).toBeLessThanOrEqual(beforeLive + 100);
  await expect(window.getByText("LIVE_AFTER_5000", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "回到最新内容", exact: true }).click();
  await expect(window.getByText("LIVE_AFTER_5000", { exact: true })).toBeVisible();
  await append(request, ids.act_id, "LIVE_FOLLOWING_5001");
  await expect(window.getByText("LIVE_FOLLOWING_5001", { exact: true })).toBeVisible();
  expect(errors).toEqual([]);
  await testInfo.attach("manuscript-scale-metrics", { body: JSON.stringify({ project: testInfo.project.name, realEvents: records.length, seedMs, initialLoadMs, initialMounted, initialElements, scrollP95Ms, scrollMeasurements, bufferedLiveMs }), contentType: "application/json" });
});

for (const occupant of ["agent", "human"] as const) {
  test(`a guest's rendered private cache is hidden when their seat changes to ${occupant}`, async ({ page, request }) => {
    const ids = await sample(request);
    const seats = await characterSeats(request, ids.channel_id);
    const sub = await request.post(`${API}/acts/${ids.act_id}/sub-channels`, { data: { kind: "private", member_seat_ids: [seats[0].id, seats[1].id] } });
    expect(sub.status()).toBe(201);
    const subId = (await sub.json()).id as string;
    const invite = await invitation(request, ids.channel_id, seats[0].id);
    await join(page, invite);
    const message = await request.post(`${API}/sub-channels/${subId}/messages`, { data: { seat_id: seats[0].id, text: "PRIVATE_CACHE_BEFORE_SEAT_CHANGE" } });
    expect(message.status()).toBe(201);
    await page.getByRole("button", { name: "私下（1 条）", exact: true }).click();
    await expect(page.getByText(/PRIVATE_CACHE_BEFORE_SEAT_CHANGE/)).toBeVisible();
    if (occupant === "agent") {
      const transfer = await request.patch(`${API}/seats/${seats[0].id}`, { data: { occupant: { kind: "agent" } } });
      expect(transfer.ok()).toBeTruthy();
    } else {
      const replacement = await invitation(request, ids.channel_id, seats[0].id);
      const token = new URL(replacement.url, "http://localhost").pathname.split("/").at(-1)!;
      const claim = await request.post(`${API}/invites/${token}/claim`, { data: { display_name: "替换访客" } });
      expect(claim.ok()).toBeTruthy();
    }
    await expect(page.getByRole("heading", { name: "暂时无法进入这个席位", exact: true })).toBeVisible();
    await expect(page.getByText(/PRIVATE_CACHE_BEFORE_SEAT_CHANGE/)).toHaveCount(0);
    await expect(page.locator(".hand-tray")).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole("heading", { name: "暂时无法进入这个席位", exact: true })).toBeVisible();
    await expect(page.getByText(/PRIVATE_CACHE_BEFORE_SEAT_CHANGE/)).toHaveCount(0);
  });
}

test("an owner restores their own role across routes and refresh, then loses it to another human", async ({ page, request }) => {
  const ids = await sample(request);
  const seats = await characterSeats(request, ids.channel_id);
  let subscriptions = 0;
  page.on("websocket", socket => { socket.on("framereceived", frame => {
    const message = JSON.parse(String(frame.payload)) as { type: string };
    if (message.type === "subscribed") subscriptions += 1;
  }); });
  await page.goto(`/theatre/${ids.channel_id}`);
  await page.getByRole("button", { name: "使用此角色", exact: true }).first().click();
  await expect(page.locator(".view-indicator, .mobile-role-name").filter({ visible: true }).first()).toBeVisible();
  await page.reload();
  await expect(page.locator(".hand-tray")).toBeVisible();
  const modes = await page.evaluate(() => JSON.parse(sessionStorage.getItem("fireside.view.v1") ?? "{}") as Record<string, { seatId: string }>);
  expect(modes[ids.channel_id].seatId).toBe(seats[0].id);
  await page.goto(`/channels/${ids.channel_id}/world?tab=entities&entity=${seats[0].entity_id}`);
  await expect(page.locator(".view-indicator, .mobile-role-name").filter({ visible: true }).first()).toBeVisible();
  await page.reload();
  await expect(page.locator(".view-indicator, .mobile-role-name").filter({ visible: true }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "我所知", exact: true })).toBeVisible();
  const remembered = new URL(page.url());
  const rememberedRoute = remembered.pathname + remembered.search;
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "首页", exact: true })).toBeVisible();
  const previousSubscriptions = subscriptions;
  await page.locator(`a[href="${rememberedRoute}"]`).first().click();
  await expect.poll(() => subscriptions).toBeGreaterThan(previousSubscriptions);
  await expect(page).toHaveURL((url) => url.pathname + url.search === rememberedRoute);
  await expect(page.locator(".view-indicator, .mobile-role-name").filter({ visible: true }).first()).toBeVisible();
  expect(await page.evaluate((channel) => {
    const choices = JSON.parse(sessionStorage.getItem("fireside.view.v1") ?? "{}") as Record<string, { seatId: string }>;
    return choices[channel].seatId;
  }, ids.channel_id)).toBe(seats[0].id);
  const replacement = await invitation(request, ids.channel_id, seats[0].id);
  const token = new URL(replacement.url, "http://localhost").pathname.split("/").at(-1)!;
  const claim = await request.post(`${API}/invites/${token}/claim`, { data: { display_name: "其他真人" } });
  expect(claim.ok()).toBeTruthy();
  await expect(page.locator(".view-indicator, .mobile-role-name").filter({ visible: true }).first()).toHaveCount(0);
  // The banner also disappears while the identity query refreshes. Wait for the
  // settled identity before checking the persisted choice or navigating again.
  await expect.poll(() => page.evaluate((channel) => {
    const choices = JSON.parse(sessionStorage.getItem("fireside.view.v1") ?? "{}") as Record<string, { seatId: string }>;
    return choices[channel];
  }, ids.channel_id)).toBeUndefined();
  await page.goto(`/theatre/${ids.channel_id}`);
  await expect(page.getByRole("heading", { name: "选择角色席位", exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "选择角色席位", exact: true })).toBeVisible();
});

test("disabled controls expose their reason and a human turn announces only the current seat", async ({ page, request }) => {
  const ids = await sample(request);
  const seats = await characterSeats(request, ids.channel_id);
  await page.goto(`/channels/${ids.channel_id}`);
  if (page.viewportSize()!.width <= 760) await page.getByRole("button", { name: "本幕工具", exact: true }).click();
  const commit = page.getByRole("button", { name: "这一幕定稿", exact: true });
  await expect(commit).toBeDisabled();
  const reason = await commit.getAttribute("title");
  expect(reason).toBeTruthy();
  await expect(commit).toHaveAccessibleDescription(reason!);
  expect(await commit.getAttribute("aria-describedby")).toBeTruthy();
  await page.goto(`/theatre/${ids.channel_id}`);
  await page.getByRole("button", { name: "使用此角色", exact: true }).first().click();
  await expect(page.locator(".hand-tray")).toBeVisible();
  const run = await request.post(`${API}/acts/${ids.act_id}/runs`, { data: {} });
  expect(run.status()).toBe(202);
  const runId = (await run.json()).id as string;
  const announcement = page.locator('.hand-tray [aria-live="assertive"]');
  await expect(announcement).toContainText("轮到");
  await expect(announcement).toContainText("出手");
  await expect(announcement).toHaveAttribute("aria-atomic", "true");
  await expect(page.getByRole("textbox", { name: "台词", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "出手", exact: true })).toBeDisabled();
  const live = page.locator(".script-paper .script-live-status");
  await expect(live).toHaveAttribute("aria-live", "polite");
  await expect(page.locator('.script-act [aria-live]')).toHaveCount(0);
  await page.getByRole("textbox", { name: "台词", exact: true }).fill("我来核对这一回合的记录。");
  await page.getByRole("button", { name: "出手", exact: true }).click();
  await expect(page.getByText("我来核对这一回合的记录。", { exact: false }).first()).toBeVisible();
  await expect(announcement).toHaveText("");
  // Cancel before another round can request the same human again.
  const cancel = await request.post(`${API}/runs/${runId}/cancel`);
  expect(cancel.ok()).toBeTruthy();
  expect(seats.length).toBeGreaterThan(0);
});
