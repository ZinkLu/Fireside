import { expect, test, type Page } from "@playwright/test";
import { API, awaitFloor, collectRollStage, DESKTOP, openGame, openPanel, readToLatest, sampleVersion, watchErrors } from "./helpers";

interface SessionPayload {
  token: string;
}

const story = (page: Page) => page.getByRole("region", { name: "这一局的记录" });

async function joinFriend(host: Page, friend: Page) {
  await openPanel(host, "座位");
  const row = host.getByRole("list", { name: "座位列表", exact: true }).getByTestId("seat-card").filter({ hasText: "方小满" });
  await row.getByRole("radio", { name: "留给朋友", exact: true }).click();
  await friend.goto(await host.getByLabel("邀请链接").inputValue());
  await friend.getByLabel("你的名字").fill("小林");
  await friend.getByRole("button", { name: "加入对局" }).click();
  await friend.waitForURL(/\/play\/gam_/);
  await expect(friend.getByRole("textbox", { name: "方小满说" })).toBeVisible();
}

test("Public, threshold and secret GM rolls render in two live windows without reload @smoke", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();

  try {
    await openGame(host, versionId, { GM: "me", "方小满": "open" });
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
    await Promise.all([collectRollStage(host), collectRollStage(friend)]);
    await expect(story(host).getByTestId("roll-result").filter({ hasText: "听见风声" })).toBeVisible();
    await expect(story(friend).getByTestId("roll-result").filter({ hasText: "听见风声" })).toBeVisible();

    await gmRoll("破开门闩", 13);
    await Promise.all([collectRollStage(host), collectRollStage(friend)]);
    await expect(story(host).getByTestId("roll-result").filter({ hasText: "破开门闩" })).toBeVisible();
    await expect(story(friend).getByTestId("roll-result").filter({ hasText: "破开门闩" })).toBeVisible();
    await expect(story(friend).getByText(/掷出 13 或以上即成功/)).toBeVisible();
    const thresholdCard = story(friend).getByTestId("roll-result").filter({ hasText: "破开门闩" });
    await expect(thresholdCard).toHaveAttribute("aria-label", /成功|失败/);
    await expect(thresholdCard).toHaveAttribute("data-verdict", /success|fail/);
    await expect(thresholdCard).toHaveAccessibleName(/破开门闩/);

    await gmRoll("袖中暗器", undefined, true);
    await collectRollStage(host);
    await expect(story(host).getByTestId("roll-result").filter({ hasText: "袖中暗器" })).toBeVisible();
    await expect(story(friend).getByText("GM 在帷幕后掷了骰。")).toBeVisible();
    await expect(story(friend).getByText("袖中暗器")).toHaveCount(0);

    for (const canvas of await story(friend).locator("[data-testid='roll-result'] canvas").all()) {
      expect((await canvas.boundingBox())?.width).toBeLessThanOrEqual(50);
    }

    expect(navigations).toEqual([]);
    expect(hostErrors).toEqual([]);
    expect(friendErrors).toEqual([]);
  } finally {
    await hostContext.close();
  }
});

test("The reading size control receives pointer events above the story mask @smoke", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  await openGame(page, versionId, { GM: "me" });
  await page.getByRole("button", { name: "牌桌选项" }).click();
  const sizes = page.getByRole("radiogroup", { name: "阅读字号" });
  await expect(sizes).toBeVisible();
  const option = sizes.getByRole("radio", { name: "宽松" });
  expect(await option.evaluate(element => {
    const bounds = element.getBoundingClientRect();
    const hit = document.elementFromPoint(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);

    return hit === element || Boolean(hit && element.contains(hit));
  })).toBe(true);
  await option.click();
  await expect(option).toHaveAttribute("aria-checked", "true");
});

test("The latest cue counts discrete records, returns to the bottom and resets @smoke", async ({ page, request }) => {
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
  await expect(page.getByTestId("story-dock")).toHaveAttribute("aria-hidden", "true");
  await cue.click();
  await expect(page.getByTestId("latest-cue")).toHaveCount(0);
  await expect(page.getByTestId("story-dock")).not.toHaveAttribute("aria-hidden", "true");
  await expect.poll(async () => scroller.evaluate(element => element.scrollHeight - element.clientHeight - element.scrollTop)).toBeLessThanOrEqual(2);

  await scroller.evaluate(element => { element.scrollTop = 0; element.dispatchEvent(new Event("scroll")); });
  await narrate("新内容四");
  await expect(page.getByRole("button", { name: "1 条新内容，回到最新", exact: true })).toBeVisible();
});

test("Speech and action with paired punctuation do not get a second wrapper @smoke", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  const url = await openGame(page, versionId, { "方小满": "me" });
  // The Narrator opens and calls on the cast; read the opening beats once this seat holds the floor.
  const gameId = url.split("/").at(-1)!;
  await awaitFloor(request, gameId, "方小满");
  await readToLatest(page, gameId);
  await page.getByRole("textbox", { name: "方小满说" }).fill("「不要回头。」");
  await page.getByRole("textbox", { name: "方小满做" }).fill("（握紧刀柄）");
  await page.getByRole("form", { name: "发言" }).getByRole("button", { name: "发送" }).click();
  const speech = story(page).locator("[data-kind='speech']").filter({ hasText: "「不要回头。」" });
  const action = story(page).locator("[data-kind='action']").filter({ hasText: "（握紧刀柄）" });
  await expect(speech).toBeVisible();
  await expect(action).toBeVisible();

  // Drain any fast AI replies so the seamless player composer is active when measuring alignment.
  let geometry: {
    whoRightDelta: number;
    bodyLeftDelta: number;
    cardBorder: string;
    speechBorder: string;
    speechFontSize: number;
    actionFontSize: number;
  } | null = null;

  await expect(async () => {
    const advanceCard = page.getByTestId("story-advance");

    if (await advanceCard.isVisible()) await advanceCard.click();

    geometry = await page.evaluate(() => {
      const feedWho = document.querySelector("[data-testid='story-lines'] [data-testid='line-who']");
      const feedLine = document.querySelector("[data-testid='story-lines'] [data-testid='story-line']");
      const dockCard = document.querySelector("[data-testid='story-dock'] [data-testid='dock-card']");
      const composerName = document.querySelector("[data-testid='story-dock'] [data-testid='composer-name']");
      const composerSpeech = document.querySelector("[data-testid='story-dock'] [data-testid='composer-speech']");
      const composerAction = document.querySelector("[data-testid='story-dock'] [data-testid='composer-action']");

      if (!feedWho || !feedLine || !dockCard || !composerName || !composerSpeech || !composerAction) return null;

      return {
        whoRightDelta: Math.abs(composerName.getBoundingClientRect().right - feedWho.getBoundingClientRect().right),
        bodyLeftDelta: Math.abs(composerSpeech.getBoundingClientRect().left - feedLine.getBoundingClientRect().left),
        cardBorder: getComputedStyle(dockCard).borderTopWidth,
        speechBorder: getComputedStyle(composerSpeech).borderBottomWidth,
        speechFontSize: Number.parseFloat(getComputedStyle(composerSpeech).fontSize),
        actionFontSize: Number.parseFloat(getComputedStyle(composerAction).fontSize),
      };
    });

    expect(geometry).not.toBeNull();
  }).toPass({ timeout: 10000 });

  expect(geometry).not.toBeNull();
  expect(geometry?.whoRightDelta).toBeLessThanOrEqual(1);
  expect(geometry?.bodyLeftDelta).toBeLessThanOrEqual(1);
  expect(geometry?.cardBorder).toBe("0px");
  expect(geometry?.speechBorder).toBe("0px");
  expect(geometry?.actionFontSize).toBeLessThan(geometry?.speechFontSize ?? 0);

  for (const line of [speech, action]) {
    await expect(line).toHaveAttribute("data-quoted", "true");

    const wrappers = await line.getByTestId("line-text").evaluate(element => ({
      before: getComputedStyle(element, "::before").content,
      after: getComputedStyle(element, "::after").content,
    }));

    expect(wrappers).toEqual({ before: "none", after: "none" });
  }
});

test("Typography assets, two-line scene cues and the single primary action are live", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  const url = await openGame(page, versionId, { GM: "me" });
  const gameId = url.split("/").at(-1)!;
  const narrationResponse = await request.post(`${API}/games/${gameId}/narration`, { data: { text: "雪落在灯塔外的石阶上。", client_key: "narration-typography" } });
  expect(narrationResponse.ok()).toBe(true);
  const response = await request.post(`${API}/games/${gameId}/scene`, { data: { title: "Act II · 灯塔", time: "子时", client_key: "scene-typography" } });
  expect(response.ok()).toBe(true);
  const scene = story(page).getByTestId("scene-cue").filter({ hasText: "Act II" });
  await expect(scene.getByTestId("scene-cue-meta")).toHaveText("子时");
  await expect(scene.getByTestId("scene-cue-title")).toHaveText("Act II · 灯塔");
  const narration = story(page).getByTestId("narration").first();
  await expect(narration).toBeVisible();
  await page.evaluate(async () => { await document.fonts.ready; });

  const typography = await narration.evaluate(element => {
    const style = getComputedStyle(element);

    return { family: style.fontFamily, size: style.fontSize, line: style.lineHeight };
  });

  const unifiedStack = /^"?Rubik Variable"?,\s*"?Glow Sans SC"?/;
  expect(unifiedStack.test(typography.family), typography.family).toBe(true);
  expect(typography.size).toBe("17px");
  expect(typography.line).toBe("32px");
  expect(await scene.getByTestId("scene-cue-title").evaluate(element => getComputedStyle(element).fontFamily)).toMatch(unifiedStack);
  expect(await scene.getByTestId("scene-cue-meta").evaluate(element => getComputedStyle(element).fontFamily)).toMatch(unifiedStack);
  const resources = await page.evaluate(() => performance.getEntriesByType("resource").map(entry => entry.name));

  for (const asset of ["rubik-latin-wght-normal", "glow-sans-sc-common-regular", "glow-sans-sc-common-bold"]) {
    expect(resources.some(name => name.includes(asset)), asset).toBe(true);
  }

  for (const retired of ["source-serif-4", "noto-serif-sc", "lxgw-wenkai"]) {
    expect(resources.some(name => name.includes(retired)), retired).toBe(false);
  }

  await expect(page.locator("[data-testid='story-dock'] [data-variant='primary']")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "发送", exact: true })).toHaveAttribute("data-variant", "primary");
  await expect(page.getByRole("button", { name: "自动推进", exact: true })).toHaveCount(0);
  await expect(page.getByTestId("story-advance")).toHaveCount(0);
});

test("Collapsible wings, chapter jump, and ended chronicle index work smoothly @smoke", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  const url = await openGame(page, versionId, { GM: "me" });
  const gameId = url.split("/").at(-1)!;
  const errors = watchErrors(page);

  await expect(page.getByRole("complementary", { name: "只读资料与场记" }).getByRole("tab")).toHaveCount(2);
  await expect(page.getByRole("complementary", { name: "互动与记录" }).getByRole("tab")).toHaveCount(3);

  // Create a scene transition, narration, and a threshold check.
  expect((await request.post(`${API}/games/${gameId}/narration`, {
    data: { text: "亭中炉火微暗。", client_key: "new-ui-1" },
  })).ok()).toBe(true);
  expect((await request.post(`${API}/games/${gameId}/scene`, {
    data: { title: "断崖灯塔", time: "丑时三刻", client_key: "new-ui-2" },
  })).ok()).toBe(true);
  expect((await request.post(`${API}/games/${gameId}/narration`, {
    data: { text: "雾海里闪过一道白光。", client_key: "new-ui-3" },
  })).ok()).toBe(true);
  expect((await request.post(`${API}/games/${gameId}/gm-rolls`, {
    data: { actor: "守灯人", formula: "1d20+2", target: 12, reason: "稳住缆绳", secret: false, client_key: "new-ui-4" },
  })).ok()).toBe(true);
  await collectRollStage(page);

  // Chapter navigation in the left wing lists and jumps to the scene.
  const chapterBtn = page.getByRole("list", { name: "本局幕次" }).getByRole("button", { name: /断崖灯塔.*丑时三刻/ });
  await expect(chapterBtn).toBeVisible();
  await chapterBtn.click();
  await expect(story(page).locator("[data-testid='feed-item'][data-highlighted]")).toHaveCount(1);

  // Collapse and reopen both wings for focused reading; topbar surfaces current scene when left wing collapses.
  await page.getByRole("button", { name: "收起左栏" }).click();
  await expect(page.getByTestId("table-columns")).toHaveAttribute("data-left-collapsed", "true");
  await expect(page.getByTestId("topbar-scene")).toHaveText("断崖灯塔");
  await page.getByRole("button", { name: "收起右栏" }).click();
  await expect(page.getByTestId("table-columns")).toHaveAttribute("data-right-collapsed", "true");
  await page.getByRole("button", { name: "展开左栏" }).click();
  await page.getByRole("button", { name: "展开右栏" }).click();
  await expect(page.getByTestId("table-columns")).not.toHaveAttribute("data-left-collapsed", "true");
  await expect(page.getByTestId("table-columns")).not.toHaveAttribute("data-right-collapsed", "true");

  // Story stream stays free of split-group audience tags.
  const sceneEntry = story(page).getByTestId("feed-item").filter({ hasText: "雾海里闪过一道白光。" });
  await expect(sceneEntry).not.toContainText("可见范围");

  // Ending the session switches the left wing to the navigable chronicle index and collapses the write wing.
  expect((await request.post(`${API}/games/${gameId}/end`, { data: {} })).ok()).toBe(true);
  await expect(page.getByRole("tab", { name: "本局索引" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("table-columns")).toHaveAttribute("data-right-collapsed", "true");
  await expect(page.getByRole("list", { name: "本局检定索引" }).getByRole("button", { name: /稳住缆绳/ })).toBeVisible();
  await expect(page.getByTestId("dock-ended")).toBeVisible();
  await expect(page.getByRole("region", { name: "本局小结" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("Single-focus playback dock advances multi-beat narration and preserves drafts while typing", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();

  try {
    const url = await openGame(host, versionId, { GM: "me", "方小满": "open" });
    const gameId = url.split("/").at(-1)!;
    await joinFriend(host, friend);
    const friendErrors = watchErrors(friend);

    // Push a two-beat GM narration (reading beats split at a blank line) while the player is idle -> dock switches to single-focus playback card.
    const firstBatch = await request.post(`${API}/games/${gameId}/narration`, {
      data: { text: "第一段雪落无声。\n\n第二段檐铃轻晃。", client_key: "dock-batch-1" },
    });

    expect(firstBatch.ok()).toBe(true);

    const advanceCard = friend.getByTestId("story-advance");
    await expect(advanceCard).toBeVisible();
    await expect(friend.getByRole("textbox", { name: "方小满说" })).toHaveCount(0);
    await expect(story(friend)).toContainText("第一段雪落无声。");
    await expect(story(friend)).not.toContainText("第二段檐铃轻晃。");

    // Advance until both beats settle and the composer returns cleanly.
    for (let step = 0; step < 5; step += 1) {
      if ((await advanceCard.count()) === 0) break;
      await advanceCard.click();
    }

    await expect(story(friend)).toContainText("第二段檐铃轻晃。");
    await expect(advanceCard).toHaveCount(0);
    const speechBox = friend.getByRole("textbox", { name: "方小满说" });
    await expect(speechBox).toBeVisible();

    // Typing protection: new narration arriving while drafting keeps the composer and draft intact under a compact notice.
    await speechBox.fill("先别推门");

    const secondBatch = await request.post(`${API}/games/${gameId}/narration`, {
      data: { text: "第三段寒风入户。\n\n第四段火光微摇。", client_key: "dock-batch-2" },
    });

    expect(secondBatch.ok()).toBe(true);

    const notice = friend.getByTestId("dock-notice");
    await expect(notice).toBeVisible();
    await expect(advanceCard).toHaveCount(0);
    await expect(speechBox).toBeVisible();
    await expect(speechBox).toHaveValue("先别推门");

    for (let step = 0; step < 5; step += 1) {
      if ((await notice.count()) === 0) break;
      await notice.click();
    }

    await expect(story(friend)).toContainText("第四段火光微摇。");
    await expect(notice).toHaveCount(0);
    await expect(speechBox).toHaveValue("先别推门");
    expect(friendErrors).toEqual([]);
  } finally {
    await hostContext.close();
  }
});

test("Durable reading progress resumes on refresh and catches up on posts and jump-to-latest", async ({ page: friend, browser, request }) => {
  test.setTimeout(90_000);
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();

  try {
    const url = await openGame(host, versionId, { GM: "me", "方小满": "open" });
    const gameId = url.split("/").at(-1)!;
    await joinFriend(host, friend);

    interface Progress {
      last_read_seq: number;
      unread_count: number;
    }

    const progress = async (): Promise<Progress> => friend.evaluate(async (id) => {
      const stored = Object.values({ ...sessionStorage }).find(value => value.includes("token"));
      const session: SessionPayload | null = stored ? JSON.parse(stored) : null;
      const response = await fetch(`/api/v1/games/${id}`, { headers: { Authorization: `Bearer ${session?.token ?? ""}` } });
      const detail: Progress = await response.json();

      return detail;
    }, gameId);

    // The human GM gives the friend the floor before each contribution.
    const giveFloor = async () => {
      const detail: { seats: { id: string; name: string }[] } = await (await request.get(`${API}/games/${gameId}`)).json();
      const seat = detail.seats.find(item => item.name === "方小满");

      if (!seat) throw new Error("Missing seat: 方小满");
      const response = await request.post(`${API}/games/${gameId}/call`, { data: { seat_ids: [seat.id] } });
      expect(response.ok()).toBe(true);
    };

    const guestPost = async (text: string) => {
      await giveFloor();

      const status = await friend.evaluate(async ({ id, speech }) => {
        const stored = Object.values({ ...sessionStorage }).find(value => value.includes("token"));
        const session: SessionPayload | null = stored ? JSON.parse(stored) : null;

        const response = await fetch(`/api/v1/games/${id}/posts`, {
          method: "POST",
          headers: { Authorization: `Bearer ${session?.token ?? ""}`, "Content-Type": "application/json" },
          body: JSON.stringify({ speech, client_key: `catch-up-${speech}` }),
        });

        return response.status;
      }, { id: gameId, speech: text });

      expect(status).toBe(200);
    };

    const narrate = async (text: string) => {
      const response = await request.post(`${API}/games/${gameId}/narration`, {
        data: { text, client_key: `durable-${text.slice(0, 24)}` },
      });

      expect(response.ok()).toBe(true);
    };

    const eventSeq = async (text: string): Promise<number> => {
      const payload: { events: { seq: number; text: string }[] } = await (await request.get(`${API}/games/${gameId}/events`)).json();
      const event = payload.events.find(item => item.text === text);

      if (!event) throw new Error(`Missing event: ${text}`);

      return event.seq;
    };

    // Typing protection keeps the composer mounted while three unread events arrive.
    const speech = friend.getByRole("textbox", { name: "方小满说" });
    await speech.fill("草稿不会在操作时丢失");

    const oldFirst = `旧第一段${"雪落无声。".repeat(24)}`;

    for (const text of [oldFirst, "旧第二段", "旧第三段"]) await narrate(text);
    await expect(story(friend).getByText(oldFirst, { exact: true })).toBeVisible();
    await expect(story(friend).getByText("旧第二段", { exact: true })).toHaveCount(0);
    await expect(speech).toHaveValue("草稿不会在操作时丢失");
    const firstSeq = await eventSeq(oldFirst);

    // Finish only the active streaming beat; the next two stay queued until the reader continues.
    await friend.getByTestId("dock-notice").click();
    await expect.poll(async () => (await progress()).last_read_seq).toBe(firstSeq);

    // Posting flushes earlier unread beats, submits the intact draft, and durably catches this viewer up.
    await giveFloor();
    await friend.getByRole("form", { name: "发言" }).getByRole("button", { name: "发送" }).click();
    await expect(story(friend).getByText("旧第三段", { exact: true })).toBeVisible();
    await expect(story(friend).getByText("草稿不会在操作时丢失", { exact: true })).toBeVisible();
    await expect(speech).toHaveValue("");
    const ownSeq = await eventSeq("草稿不会在操作时丢失");
    await expect.poll(async () => (await progress()).last_read_seq).toBe(ownSeq);
    expect((await progress()).unread_count).toBe(0);

    // Let three events accumulate while this viewer is away, then re-enter at the saved cursor.
    await friend.goto("about:blank");

    for (const text of ["refresh 第一段", "refresh 第二段", "refresh 第三段"]) await narrate(text);
    const refreshFirstSeq = await eventSeq("refresh 第一段");
    const refreshSecondSeq = await eventSeq("refresh 第二段");
    await friend.goto(url);
    await expect(story(friend).getByText("refresh 第一段", { exact: true })).toBeVisible();
    await expect(story(friend).getByText("refresh 第二段", { exact: true })).toHaveCount(0);
    await friend.getByTestId("story-advance").click();
    await expect.poll(async () => (await progress()).last_read_seq).toBe(refreshFirstSeq);

    // A second refresh resumes at the next unread event rather than dumping the remaining queue.
    await friend.reload();
    await expect(story(friend).getByText("refresh 第二段", { exact: true })).toBeVisible();
    await expect(story(friend).getByText("refresh 第三段", { exact: true })).toHaveCount(0);
    await expect(friend.getByTestId("story-advance")).toBeVisible();
    await friend.getByTestId("story-advance").click();
    await expect.poll(async () => (await progress()).last_read_seq).toBe(refreshSecondSeq);

    // Build a long, fully caught-up transcript, then leave the bottom before three new arrivals.
    await guestPost("先跟上这一段");

    for (let index = 0; index < 8; index += 1) await narrate(`铺底 ${String(index)} ${"雪落无声。".repeat(12)}`);
    await guestPost("已读到铺底");
    await expect(story(friend).getByText("已读到铺底", { exact: true })).toBeVisible();
    await expect.poll(async () => story(friend).evaluate(element => element.scrollHeight > element.clientHeight)).toBe(true);

    // Let follow-scroll settle, then use a real upward wheel gesture to register reading-away intent.
    await friend.waitForTimeout(1000);
    await story(friend).hover();
    await friend.mouse.wheel(0, -1600);
    await expect(friend.getByRole("button", { name: /回到最新/ })).toBeVisible();

    for (const text of ["最新一段", "最新二段", "最新三段"]) await narrate(text);
    const latestSeq = await eventSeq("最新三段");

    await friend.getByRole("button", { name: /回到最新/ }).click();
    await expect(story(friend).getByText("最新三段", { exact: true })).toBeVisible();
    await expect(friend.getByTestId("story-advance")).toHaveCount(0);
    await expect.poll(async () => (await progress()).last_read_seq).toBe(latestSeq);
    expect((await progress()).unread_count).toBe(0);
  } finally {
    await hostContext.close();
  }
});

test("Pending roll prompt reuses the centered breathing D20 button and launches the full-screen roll tray stage", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();

  try {
    await openGame(host, versionId, { GM: "me", "方小满": "open" });
    await joinFriend(host, friend);
    const friendErrors = watchErrors(friend);

    await openPanel(host, "GM");
    await host.getByRole("button", { name: "方小满的操作" }).click();
    await host.getByRole("menuitem", { name: "请掷骰" }).click();
    const dialog = host.getByRole("dialog", { name: "请方小满掷骰" });
    await dialog.getByLabel("为了什么").fill("察看后院门闩");
    await dialog.getByLabel("骰式", { exact: true }).fill("1d20+4");
    await dialog.getByLabel("门槛（可选）").fill("13");
    await dialog.getByRole("button", { name: "发出请求" }).click();
    await expect(dialog).toHaveCount(0);

    const prompt = friend.locator("[data-testid='roll-prompt'][data-mode='mine']");
    await expect(prompt).toBeVisible();
    await expect(prompt.getByTestId("roll-prompt-die")).toHaveCount(0);

    const rollBtn = prompt.getByRole("button", { name: /^掷 1d20\+4/ });
    await expect(rollBtn).toBeVisible();
    const emblem = rollBtn.locator("[data-testid='dice-emblem'][data-framed][data-breathing]");
    await expect(emblem).toBeVisible();

    await rollBtn.click({ trial: true });

    // Read both rectangles in one animation frame while the breathing cue is moving.
    const { btnBox, emblemBox } = await emblem.evaluate(node => {
      const button = node.closest("button");

      return { btnBox: button?.getBoundingClientRect().toJSON(), emblemBox: node.getBoundingClientRect().toJSON() };
    });

    expect(btnBox).not.toBeNull();
    expect(emblemBox).not.toBeNull();

    if (btnBox && emblemBox) {
      const btnCenterY = btnBox.y + btnBox.height / 2;
      const emblemCenterY = emblemBox.y + emblemBox.height / 2;
      expect(Math.abs(emblemCenterY - btnCenterY)).toBeLessThanOrEqual(1.5);
      expect(emblemBox.x).toBeGreaterThanOrEqual(btnBox.x);
      expect(emblemBox.x + emblemBox.width).toBeLessThanOrEqual(btnBox.x + btnBox.width);

      // Press-and-drag grabs the dice into hand; pressing Escape cancels without submitting a roll.
      const cx = btnBox.x + btnBox.width / 2;
      const cy = btnBox.y + btnBox.height / 2;
      await friend.mouse.move(cx, cy);
      await friend.mouse.down();
      await friend.mouse.move(cx - 80, cy - 90, { steps: 5 });

      const grabStage = friend.getByTestId("roll-stage");
      await expect(grabStage).toHaveAttribute("data-phase", "grabbed");
      await friend.keyboard.press("Escape");
      await friend.mouse.up();
      await expect(grabStage).toHaveCount(0);
      await expect(prompt).toBeVisible();

      // Press-and-fling releases the dice across the tray, submits the authoritative roll, and waits for click to collapse.
      await friend.mouse.move(cx, cy);
      await friend.mouse.down();
      await friend.mouse.move(cx - 120, cy - 160, { steps: 6 });
      await expect(grabStage).toHaveAttribute("data-phase", "grabbed");
      await friend.mouse.move(cx - 320, cy - 360, { steps: 4 });
      await friend.mouse.up();
    } else {
      await rollBtn.click();
    }

    const stage = friend.getByTestId("roll-stage");
    await expect(stage).toBeVisible();
    await expect(stage).toHaveAttribute("data-phase", "rolling");
    await expect(stage).toHaveAttribute("data-verdict", "neutral");
    const stageBox = await stage.boundingBox();
    expect(stageBox?.width ?? 0).toBeGreaterThanOrEqual(1200);
    expect(stageBox?.height ?? 0).toBeGreaterThanOrEqual(700);

    // Stage reveals the settled die & verdict and waits for the player to click before collapsing into a card.
    await expect(stage).toHaveAttribute("data-phase", "revealed");
    await expect(stage).not.toHaveAttribute("data-verdict", "neutral");
    const card = story(friend).getByTestId("roll-result").filter({ hasText: "察看后院门闩" });
    await friend.waitForTimeout(350);
    await expect(stage).toHaveAttribute("data-phase", "revealed");
    await expect(card).toBeHidden();

    await stage.click();
    await expect(card).toBeVisible();
    await expect(stage).toHaveCount(0);
    await expect(card).toHaveAttribute("data-settled", "true");
    expect(friendErrors).toEqual([]);
  } finally {
    await hostContext.close();
  }
});
