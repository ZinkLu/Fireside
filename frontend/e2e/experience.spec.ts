import { expect, test, type Page } from "@playwright/test";
import { API, DESKTOP, openGame, openPanel, sampleVersion, watchErrors } from "./helpers";

const story = (page: Page) => page.getByRole("region", { name: "这一局的记录" });

async function joinFriend(host: Page, friend: Page) {
  await openPanel(host, "座位");
  const row = host.locator(".table-seat").filter({ hasText: "白小楼" });
  await row.getByRole("button", { name: "邀请朋友" }).click();
  await friend.goto(await host.getByLabel("邀请链接").inputValue());
  await friend.getByLabel("你的名字").fill("小林");
  await friend.getByRole("button", { name: "坐下" }).click();
  await friend.waitForURL(/\/play\/gam_/);
  await expect(friend.getByRole("textbox", { name: "白小楼说" })).toBeVisible();
}

test("Public, threshold and secret GM rolls render in two live windows without reload", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();
  try {
    await openGame(host, versionId, { GM: "me", "白小楼": "open" });
    await joinFriend(host, friend);
    const hostErrors = watchErrors(host);
    const friendErrors = watchErrors(friend);
    const navigations: string[] = [];
    for (const page of [host, friend]) page.on("framenavigated", frame => {
      if (frame === page.mainFrame()) navigations.push(frame.url());
    });

    const gmRoll = async (reason: string, target?: number, secret = false) => {
      await openPanel(host, "GM");
      await host.getByRole("button", { name: "主持掷骰" }).click();
      const dialog = host.getByRole("dialog", { name: "主持掷骰" });
      await dialog.getByLabel("署名").fill("守灯人");
      await dialog.getByLabel("骰式", { exact: true }).fill("1d20");
      await dialog.getByLabel("原因").fill(reason);
      if (target !== undefined) await dialog.getByLabel("门槛（可选）").fill(String(target));
      if (secret) await dialog.getByRole("checkbox", { name: "暗骰" }).check();
      await dialog.getByRole("button", { name: "提交" }).click();
      await expect(dialog).toHaveCount(0);
    };

    await gmRoll("听见风声");
    await expect(story(host).locator(".fs-roll").filter({ hasText: "听见风声" })).toBeVisible();
    await expect(story(friend).locator(".fs-roll").filter({ hasText: "听见风声" })).toBeVisible();

    await gmRoll("破开门闩", 13);
    await expect(story(host).locator(".fs-roll").filter({ hasText: "破开门闩" })).toBeVisible();
    await expect(story(friend).locator(".fs-roll").filter({ hasText: "破开门闩" })).toBeVisible();
    await expect(story(friend).getByText(/掷出 13 或以上即成功/)).toBeVisible();

    await gmRoll("袖中暗器", undefined, true);
    await expect(story(host).locator(".fs-roll").filter({ hasText: "袖中暗器" })).toBeVisible();
    await expect(story(friend).getByText("GM 在帷幕后掷了骰。")).toBeVisible();
    await expect(story(friend).getByText("袖中暗器")).toHaveCount(0);

    expect(navigations).toEqual([]);
    expect(hostErrors).toEqual([]);
    expect(friendErrors).toEqual([]);
  } finally {
    await hostContext.close();
  }
});

test("The theme palette receives pointer events above the story mask", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  await openGame(page, versionId, { GM: "me" });
  await page.getByTitle("切换牌桌主题色").click();
  const palette = page.getByRole("region", { name: "切换牌桌主题色" });
  await expect(palette).toBeVisible();
  const swatch = palette.locator(".fs-swatch-dot").nth(1);
  expect(await swatch.evaluate(element => {
    const bounds = element.getBoundingClientRect();
    const hit = document.elementFromPoint(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
    return hit === element || Boolean(hit && element.contains(hit));
  })).toBe(true);
  await swatch.click();
  await expect(swatch).toHaveAttribute("aria-pressed", "true");
});

test("The latest cue counts discrete records, returns to the bottom and resets", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  const url = await openGame(page, versionId, { GM: "me" });
  const gameId = url.split("/").at(-1)!;
  const narrate = async (text: string) => {
    const response = await request.post(`${API}/games/${gameId}/narration`, { data: { text, client_key: `follow-${text}` } });
    expect(response.ok()).toBe(true);
  };
  for (let index = 0; index < 36; index += 1) await narrate(`铺底-${String(index)}-${"雪落无声。".repeat(8)}`);
  const scroller = story(page);
  await expect(scroller.getByText(/铺底-35-/)).toBeVisible();
  expect(await scroller.evaluate(element => element.scrollHeight > element.clientHeight)).toBe(true);
  await scroller.evaluate(element => { element.scrollTop = 0; element.dispatchEvent(new Event("scroll")); });
  await expect(page.getByRole("button", { name: "回到最新", exact: true })).toBeVisible();

  await narrate("新内容一");
  await narrate("新内容二");
  await narrate("新内容三");
  const cue = page.getByRole("button", { name: "3 条新内容，回到最新", exact: true });
  await expect(cue).toBeVisible();
  await cue.click();
  await expect(page.locator(".fs-latest-cue")).toHaveCount(0);
  expect(await scroller.evaluate(element => element.scrollHeight - element.clientHeight - element.scrollTop)).toBeLessThanOrEqual(2);

  await scroller.evaluate(element => { element.scrollTop = 0; element.dispatchEvent(new Event("scroll")); });
  await narrate("新内容四");
  await expect(page.getByRole("button", { name: "1 条新内容，回到最新", exact: true })).toBeVisible();
});

test("Speech and action with paired punctuation do not get a second wrapper", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  await openGame(page, versionId, { "白小楼": "me" });
  await page.getByRole("textbox", { name: "白小楼说" }).fill("「不要回头。」");
  await page.getByRole("textbox", { name: "白小楼做" }).fill("（握紧刀柄）");
  await page.getByRole("button", { name: "发送" }).click();
  const speech = story(page).locator(".fs-line--speech").filter({ hasText: "「不要回头。」" });
  const action = story(page).locator(".fs-line--action").filter({ hasText: "（握紧刀柄）" });
  await expect(speech).toBeVisible();
  await expect(action).toBeVisible();
  for (const line of [speech, action]) {
    await expect(line).toHaveClass(/is-quoted/);
    const wrappers = await line.locator(".fs-line__text").evaluate(element => ({
      before: getComputedStyle(element, "::before").content,
      after: getComputedStyle(element, "::after").content,
    }));
    expect(wrappers).toEqual({ before: "none", after: "none" });
  }
});
