import { expect, test, type APIRequestContext } from "@playwright/test";

type Sample = { channel_id: string; branch_id: string; act_id: string };
const API = "/api/v1";
async function install(request: APIRequestContext): Promise<Sample> {
  const response = await request.post(`${API}/samples/gray-harbor/install?fresh=true`);
  expect(response.status()).toBe(201);
  return response.json();
}
async function commit(request: APIRequestContext, actId: string) {
  expect((await request.post(`${API}/acts/${actId}/summary`)).ok()).toBeTruthy();
  await expect.poll(async () => Boolean((await (await request.get(`${API}/acts/${actId}`)).json()).record.summary)).toBe(true);
  expect((await request.post(`${API}/acts/${actId}/commit`)).ok()).toBeTruthy();
}

test("single-act geometry, measured dock, keyboard menu and line controls meet stage acceptance", async ({ page, request }, testInfo) => {
  const ids = await install(request);
  for (let i = 0; i < 14; i++) expect((await request.post(`${API}/acts/${ids.act_id}/narration`, { data: { text: `港口记录 ${String(i)}。潮水退去，信使沿着石阶走向灯塔。门口的铜铃轻轻作响，远处传来海鸟的鸣叫。` } })).ok()).toBeTruthy();
  await commit(request, ids.act_id);
  await page.goto(`/channels/${ids.channel_id}`);
  await expect(page.getByRole("textbox", { name: "写下一幕的方向", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "人物", exact: true })).toHaveAttribute("aria-expanded", "false");
  const widths = testInfo.project.name === "desktop" ? [[1440, 900], [1100, 800], [390, 844]] : [[390, 844]];
  for (const [width, height] of widths) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(300);
    await page.evaluate(() => scrollTo(0, 0));
    const metrics = await page.locator(".stage-page").evaluate(root => {
      const visibleButtons = [...root.querySelectorAll("button")].filter(element => {
        const bounds = element.getBoundingClientRect();
        let visible = bounds.width > 0 && bounds.bottom > 0 && bounds.top < innerHeight;
        for (let parent: Element | null = element; parent && visible; parent = parent.parentElement) if (getComputedStyle(parent).opacity === "0" || getComputedStyle(parent).visibility === "hidden") visible = false;
        return visible;
      });
      return { textTop: root.querySelector(".script-event")!.getBoundingClientRect().top, buttons: visibleButtons.map(button => button.textContent), overflow: document.documentElement.scrollWidth > innerWidth };
    });
    expect(metrics.overflow).toBe(false);
    expect(metrics.textTop).toBeLessThanOrEqual(width <= 760 ? 160 : 180);
    if (width === 1440) expect(metrics.buttons.length, JSON.stringify(metrics.buttons)).toBeLessThanOrEqual(5);
    await page.screenshot({ path: testInfo.outputPath(`stage-committed-${width}.png`), animations: "disabled" });
    await page.evaluate(() => scrollTo(0, document.documentElement.scrollHeight));
    const last = await page.locator(".script-event").last().boundingBox();
    const dock = await page.locator(".stage-dock").boundingBox();
    expect(last!.y + last!.height).toBeLessThanOrEqual(dock!.y + 1);
  }
  if (testInfo.project.name === "desktop") await page.setViewportSize({ width: 1440, height: 900 });
  await page.evaluate(() => scrollTo(0, 0));
  const menu = page.getByRole("button", { name: "本幕操作", exact: true });
  await menu.focus();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem").first()).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByRole("menuitem", { name: "查看事件", exact: true })).toBeFocused();
  await page.keyboard.press("Home");
  await expect(page.getByRole("menuitem").first()).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toBeFocused();
  await menu.click();
  await page.getByRole("menuitem", { name: "查看事件", exact: true }).click();
  await expect(page.getByRole("link", { name: /查看第 .* 条事件的详情/ }).first()).toBeVisible();
  const line = page.locator(".script-event").first();
  const control = line.locator(".voice-line-control");
  await expect(control).toHaveCount(1);
  const before = await line.locator("p").boundingBox();
  if (testInfo.project.name === "mobile") {
    await line.locator("p").tap();
    await expect(line).toHaveClass(/is-selected/);
    await expect(control).toHaveCSS("opacity", "1");
  } else {
    await menu.focus();
    await page.mouse.move(0, 0);
    await expect(control).toHaveCSS("opacity", "0");
    await line.hover();
    await expect(control).toHaveCSS("opacity", "1");
    await page.mouse.move(0, 0);
    await line.focus();
    await expect(control).toHaveCSS("opacity", "1");
  }
  expect(await line.locator("p").boundingBox()).toEqual(before);
  await page.getByRole("textbox", { name: "写下一幕的方向", exact: true }).focus();
  const direction = page.getByRole("textbox", { name: "本幕方向", exact: true });
  await direction.fill("下一幕保留的方向");
  await direction.press("Escape");
  await expect(page.getByRole("textbox", { name: "写下一幕的方向", exact: true })).toHaveValue("下一幕保留的方向");
});

test("draft tools stay flat and character context restores focus and session preference", async ({ page, request }, testInfo) => {
  const ids = await install(request);
  await page.goto(`/channels/${ids.channel_id}`);
  const dock = page.locator(".stage-dock");
  await expect(dock.locator(".button-primary")).toHaveCount(1);
  await expect(dock.locator(".button-primary")).toContainText("继续推演");
  await dock.getByRole("button", { name: "本幕工具", exact: true }).click();
  const tools = page.getByRole("dialog", { name: /本幕工具/ });
  await expect(tools.getByRole("heading", { name: /本幕工具/ })).toBeFocused();
  const headings = await tools.locator(".act-tools > section:visible > h3").allTextContents();
  expect(headings).toEqual([...(testInfo.project.name === "mobile" ? ["本幕进度"] : []), "方向", "提醒", "旁白", "私下对话", "重推或弃掉"]);
  await expect(tools.locator(".fs-collapsible")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(dock.getByRole("button", { name: "本幕工具", exact: true })).toBeFocused();
  await dock.getByRole("button", { name: /^继续推演/ }).click();
  await expect(dock.locator(".button-primary")).toContainText("这一幕定稿");
  await expect(dock.locator(".button-primary")).toHaveCount(1);
  const speaker = page.getByRole("button", { name: /查看.+的人物信息/ }).first();
  await speaker.click();
  await expect(page.getByRole("region", { name: "人物检查", exact: true })).toBeVisible();
  if (testInfo.project.name === "desktop") {
    await expect(page.locator(".stage-characters")).toHaveCSS("width", "320px");
    await page.getByRole("button", { name: "关闭人物面板", exact: true }).click();
  } else {
    await expect(page.getByRole("dialog", { name: "人物", exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
  }
  await expect(speaker).toBeFocused();
  await page.getByRole("button", { name: "人物", exact: true }).click();
  await page.reload();
  await expect(page.getByRole("region", { name: "人物检查", exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("stage-character-context.png"), animations: "disabled" });
});

test("single-act paging loads an earlier page and preserves historical deep links", async ({ page, request }) => {
  test.setTimeout(90_000);
  const ids = await install(request);
  const seats = await (await request.get(`${API}/channels/${ids.channel_id}/seats`)).json() as { id: string; role: string }[];
  const present = seats.filter(seat => seat.role === "character").map(seat => seat.id);
  const acts = [ids.act_id];
  for (let index = 1; index <= 7; index++) {
    await request.post(`${API}/acts/${acts.at(-1)!}/narration`, { data: { text: `第 ${String(index)} 份公开记录` } });
    await commit(request, acts.at(-1)!);
    const response = await request.post(`${API}/branches/${ids.branch_id}/acts`, { data: { title: `新幕 ${String(index)}`, direction: { text: "继续核对港口记录", granularity: "intent" }, present_seat_ids: present } });
    expect(response.status()).toBe(201);
    acts.push((await response.json()).act.id as string);
  }
  await page.goto(`/channels/${ids.channel_id}`);
  await expect(page.locator(".script-act")).toHaveCount(1);
  for (let index = acts.length - 2; index >= 0; index--) {
    const pager = page.getByRole("navigation", { name: "幕间翻页" });
    const previous = pager.getByRole("link", { name: /上一幕/ });
    if (await previous.count()) await previous.click();
    else await pager.getByRole("button", { name: /上一幕/ }).click();
    await expect(page.locator(".script-act")).toHaveAttribute("id", `act-${acts[index]}`);
    await expect(page.locator(".script-act")).toHaveCount(1);
  }
  await page.reload();
  await expect(page.locator(".script-act")).toHaveAttribute("id", `act-${acts[0]}`);
  await page.getByRole("navigation", { name: "幕间翻页" }).getByRole("link", { name: /下一幕/ }).click();
  await expect(page.locator(".script-act")).toHaveAttribute("id", `act-${acts[1]}`);
});


test("a failed timeline remains an inline retry instead of an endless manuscript loader", async ({ page, request }) => {
  const ids = await install(request);
  const route = `**${API}/channels/${ids.channel_id}/timeline`;
  await page.route(route, handler => handler.fulfill({ status: 404, json: { code: "E_NOT_FOUND" } }));
  await page.goto(`/channels/${ids.channel_id}`);
  await expect(page.getByRole("alert")).toContainText("找不到这项内容");
  await page.unroute(route);
  await page.getByRole("button", { name: "重新加载", exact: true }).click();
  await expect(page.getByRole("button", { name: /^继续推演/ })).toBeVisible();
});
