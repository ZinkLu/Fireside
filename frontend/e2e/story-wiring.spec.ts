import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { API, collectRollStage, openPanel, readToLatest, sampleVersion, watchErrors } from "./helpers";

interface GameOut {
  id: string;
  seats: { id: string; role: string; name: string; on_scene: boolean }[];
}

interface LobbyOut {
  seats: { entity_id: string; name: string }[];
}

async function loaded(image: Locator) {
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate((el) => el instanceof HTMLImageElement && el.complete && el.naturalWidth > 0)).toBe(true);
}

async function switchView(page: Page, immersive: boolean) {
  await page.getByRole("button", { name: immersive ? "进入沉浸视图" : "返回事件流" }).click();
  await expect(page.getByRole("region", { name: immersive ? "此刻的故事" : "这一局的记录" })).toBeVisible();
  await expect(page.locator("html[data-story-transition]")).toHaveCount(0);
}

/** The panel section under a visible heading. */
function sectionOf(page: Page, title: string) {
  return page.getByRole("heading", { name: title, exact: true }).locator("xpath=ancestor::section[@data-testid='panel-section'][1]");
}

/** Open a human-GM Spring Pavilion table with 马长顺 played by AI and 方小满 left open for a friend. */
async function openTable(request: APIRequestContext) {
  const version = await sampleVersion(request);
  const lobby: LobbyOut = await (await request.get(`${API}/module-versions/${version}/lobby`)).json();
  const ma = lobby.seats.find((seat) => seat.name === "马长顺");
  const fang = lobby.seats.find((seat) => seat.name === "方小满");

  if (!ma || !fang) throw new Error("Expected the Spring Pavilion player characters");

  const game: GameOut = await (await request.post(`${API}/module-versions/${version}/games`, {
    data: {
      seats: [
        { occupant: "me", role: "gm" },
        { entity_id: ma.entity_id, occupant: "ai" },
        { entity_id: fang.entity_id, occupant: "open" },
      ],
    },
  })).json();

  const maSeat = game.seats.find((seat) => seat.name === "马长顺");
  const fangSeat = game.seats.find((seat) => seat.name === "方小满");

  if (!maSeat || !fangSeat) throw new Error("Expected 马长顺 and 方小满 seats");

  return { endpoint: `${API}/games/${game.id}`, gameId: game.id, maSeat, fangSeat };
}

test("Calculation cues separate discarded direct mutations from saved set_doc changes", async ({ page, request }) => {
  const errors = watchErrors(page);
  const { endpoint, gameId } = await openTable(request);

  try {
    expect((await request.post(`${endpoint}/state`, { data: { doc: "杜知礼", key: "hp", value: 27 } })).ok()).toBe(true);
    expect((await request.post(`${endpoint}/calculate`, {
      data: {
        code: "docs['杜知礼']['hp'] = 1\ndocs['杜知礼']['hp']",
        reason: "临时修改",
        client_key: "discarded-cue",
      },
    })).ok()).toBe(true);
    expect((await request.post(`${endpoint}/calculate`, {
      data: {
        code: "set_doc('杜知礼', 'hp', 5)\ndocs['杜知礼']['hp']",
        reason: "保存修改",
        client_key: "saved-cue",
      },
    })).ok()).toBe(true);

    await page.goto(`/play/${gameId}`);
    await readToLatest(page, gameId);
    const story = page.getByRole("region", { name: "这一局的记录" });
    const discarded = story.getByTestId("calc-cue").filter({ hasText: "临时修改" });
    await discarded.getByRole("button").click();
    await expect(discarded.getByText("本次未保存属性改动。", { exact: true })).toBeVisible();
    await expect(discarded).toContainText("直接修改 docs 或 rolls 的内容会被丢弃");
    await expect(discarded).toContainText("计算返回值（不代表已保存的属性）");
    await expect(discarded.locator("pre").last()).toHaveText("1");

    const saved = story.getByTestId("calc-cue").filter({ hasText: "保存修改" });
    await saved.getByRole("button").click();
    await expect(saved.getByText("已保存的属性改动", { exact: true })).toBeVisible();
    await expect(saved.locator("pre").nth(1)).toHaveText(JSON.stringify([
      { doc: "杜知礼", key: "hp", previous: 27, value: 5 },
    ], null, 2));
    await expect(saved).toContainText("计算返回值（不代表已保存的属性）");
    await expect(saved.locator("pre").last()).toHaveText("27");
    expect(errors).toEqual([]);
  } finally {
    expect((await request.delete(endpoint)).ok()).toBe(true);
  }
});

test("GM desk labels document state, shows roll basis, keeps scene presence in sync and archives document state", async ({ page, request }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const errors = watchErrors(page);
  const { endpoint, gameId, maSeat, fangSeat } = await openTable(request);

  try {
    // 马长顺 waits off scene; 方小满 is the only character in the pavilion.
    expect((await request.post(`${endpoint}/scene`, {
      data: { title: "春风亭大堂", time: "一更", place: "春风亭", members: [fangSeat.id] },
    })).ok()).toBe(true);

    // An unseated document is GM-only state; a seated character's state is shared with that seat.
    expect((await request.post(`${endpoint}/state`, { data: { doc: "杜知礼", key: "戒备", value: "按刀不动" } })).ok()).toBe(true);
    expect((await request.post(`${endpoint}/state`, { data: { seat_id: fangSeat.id, key: "伤势", value: "左臂擦伤" } })).ok()).toBe(true);
    expect((await request.post(`${endpoint}/gm-rolls`, {
      data: { actor: "方小满", formula: "1d20", reason: "察觉", target: 12, basis: "感知（察觉）+3，熟练" },
    })).ok()).toBe(true);
    expect((await request.post(`${endpoint}/roll-requests`, {
      data: { seat_id: fangSeat.id, reason: "潜行", formula: "1d20+2", target: 13, basis: "敏捷（隐匿）+2，未熟练" },
    })).ok()).toBe(true);

    await page.goto(`/play/${gameId}`);
    await collectRollStage(page);
    await readToLatest(page, gameId);

    const story = page.getByRole("region", { name: "这一局的记录" });
    const docState = story.getByTestId("state").filter({ hasText: "戒备" });
    await expect(docState.getByTestId("state-who")).toHaveText("杜知礼");
    await expect(docState.getByTestId("state-priv")).toHaveAttribute("aria-label", "仅 GM 可见");
    const seatState = story.getByTestId("state").filter({ hasText: "伤势" });
    await expect(seatState.getByTestId("state-who")).toHaveText("方小满");
    await expect(seatState.getByTestId("state-priv")).toHaveAttribute("aria-label", "仅 方小满 与 GM 可见");

    // The GM roll card and the open seat's pending roll both explain how the check was set.
    await expect(story.getByTestId("roll-result").filter({ hasText: "察觉" }).getByTestId("roll-basis")).toHaveText("依据感知（察觉）+3，熟练");
    await expect(page.locator("[data-testid='roll-prompt'][data-mode='gm'] [data-testid='roll-basis']")).toHaveText("依据敏捷（隐匿）+2，未熟练");

    await openPanel(page, "GM");
    const states = sectionOf(page, "本局状态");
    await expect(states.getByRole("heading", { name: "杜知礼", exact: true })).toBeVisible();
    await expect(states).toContainText("按刀不动");

    // An off-scene seat cannot be called on, and says why.
    const maCall = page.getByTestId("seat-card").filter({ hasText: "马长顺" }).getByRole("button", { name: "点名", exact: true });
    await expect(maCall).toBeDisabled();
    await expect(maCall).toHaveAccessibleDescription("不在场，先在「场景与在场人物」里加入场景再点名");
    await expect(page.getByTestId("seat-card").filter({ hasText: "方小满" }).getByRole("button", { name: "点名", exact: true })).toBeEnabled();

    // Saving only a membership change resets the form, so later presence changes show up in it.
    await page.getByRole("button", { name: /^切换场景/ }).click();
    const sceneForm = page.getByTestId("gm-scene-form");
    const maMember = sceneForm.getByRole("checkbox", { name: "马长顺", exact: true });
    await expect(maMember).not.toBeChecked();
    await maMember.check();
    const saved = page.waitForResponse((response) => response.url().endsWith(`/games/${gameId}/scene`) && response.request().method() === "POST");
    await sceneForm.getByRole("button", { name: "更新场景" }).click();
    expect((await saved).ok()).toBe(true);
    await expect(maCall).toBeEnabled();
    await expect(maCall).not.toHaveAttribute("title");
    await page.screenshot({ path: testInfo.outputPath("gm-desk.png") });

    expect((await request.post(`${endpoint}/scene`, { data: { remove_members: [maSeat.id] } })).ok()).toBe(true);
    await expect(maMember).not.toBeChecked();
    await expect(maCall).toBeDisabled();

    // The ended game's archive keeps the document state the GM recorded.
    expect((await request.post(`${endpoint}/end`, { data: {} })).ok()).toBe(true);
    await page.reload();
    await openPanel(page, "本局档案");
    const archived = sectionOf(page, "本局状态");
    await expect(archived.getByRole("heading", { name: "杜知礼", exact: true })).toBeVisible();
    await expect(archived).toContainText("戒备");
    await expect(archived).toContainText("按刀不动");
    await page.screenshot({ path: testInfo.outputPath("archive.png") });
    expect(errors).toEqual([]);
  } finally {
    await request.delete(endpoint);
  }
});

test("An AI seat's reply reads as its own action and speech lines without protocol tags, live and after reload", async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const errors = watchErrors(page);
  const { endpoint, gameId, maSeat, fangSeat } = await openTable(request);
  const action = "Raises the lantern toward the passage.";
  const speech = "I examine the passage before moving forward.";

  try {
    expect((await request.post(`${endpoint}/scene`, {
      data: { title: "春风亭大堂", time: "一更", place: "春风亭", members: [maSeat.id, fangSeat.id] },
    })).ok()).toBe(true);
    await page.goto(`/play/${gameId}`);
    await readToLatest(page, gameId);

    // The offline model answers 马长顺's turn with a tagged action followed by a tagged line.
    expect((await request.post(`${endpoint}/call`, { data: { seat_ids: [maSeat.id] } })).ok()).toBe(true);
    await expect.poll(async () => {
      const { events }: { events: { kind: string; author_seat_id: string | null; text: string; detail: { beats?: string[] } }[] } =
        await (await request.get(`${endpoint}/events`)).json();

      // New events store clean Markdown and no beats.
      return events
        .filter((event) => event.author_seat_id === maSeat.id)
        .map((event) => [event.kind, event.text, event.detail.beats === undefined]);
    }, { timeout: 20_000 }).toEqual([["action", action, true], ["speech", speech, true]]);

    const story = page.getByRole("region", { name: "这一局的记录" });
    const tags = /<\/?\s*(?:speech|action)/i;

    await readToLatest(page, gameId);
    await expect(story.getByTestId("line-text")).toContainText([action, speech]);
    await expect(story).not.toContainText(tags);

    await page.reload();
    await expect(story.getByTestId("line-text")).toContainText([action, speech]);
    await expect(story).not.toContainText(tags);
    expect(errors).toEqual([]);
  } finally {
    await request.delete(endpoint);
  }
});

test("Clue illustrations stay on the immersive stage and render in every clue panel", async ({ baseURL, browser, page, request }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const errors = watchErrors(page);
  const { endpoint, gameId, fangSeat } = await openTable(request);
  const guestContext = await browser.newContext({ baseURL, viewport: { width: 1440, height: 900 } });

  try {
    expect((await request.post(`${endpoint}/scene`, { data: { title: "春风亭", time: "一更", place: "春风亭" } })).ok()).toBe(true);
    expect((await request.post(`${endpoint}/narration`, { data: { text: "炭盆里的火压得很低。" } })).ok()).toBe(true);
    // The GM lays an illustrated clue on the table, then narrates on in the same moment.
    expect((await request.post(`${endpoint}/reveals`, {
      data: { title: "柜台下的血迹", text: "血迹一路拖到后院。", doc: "春风亭", image: "春风亭·打斗后的大堂" },
    })).ok()).toBe(true);
    expect((await request.post(`${endpoint}/narration`, { data: { text: "冯二娘若无其事地擦着酒碗。" } })).ok()).toBe(true);
    expect((await request.post(`${endpoint}/reveals`, {
      data: { seats: [fangSeat.id], title: "沈宅的风灯", text: "沈娘子夜里在院门口挂了一盏风灯。", doc: "沈宅" },
    })).ok()).toBe(true);

    await page.goto(`/play/${gameId}`);
    await readToLatest(page, gameId);
    await switchView(page, true);
    const stage = page.getByRole("region", { name: "此刻的故事" });
    const clue = stage.getByTestId("clue-cue").filter({ hasText: "柜台下的血迹" });
    await expect(stage.getByText("冯二娘若无其事地擦着酒碗。")).toBeVisible();
    await expect(clue).toBeVisible();
    await loaded(clue.getByRole("img", { name: "柜台下的血迹" }));
    await expect(stage.getByText("炭盆里的火压得很低。")).toBeHidden();
    // The current line leads the reading box; the clue of its moment follows it.
    const current = stage.locator("[data-testid='feed-item'][data-current]");
    await expect(current).toHaveText("冯二娘若无其事地擦着酒碗。");

    const leads = async () => {
      const box = await stage.boundingBox();
      const line = await current.boundingBox();
      const card = await clue.boundingBox();

      return Boolean(box && line && card && box.y <= line.y && line.y + line.height <= card.y && card.y < box.y + box.height);
    };

    expect(await leads()).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("immersive-clue.png") });
    // Crossing into the phone layout remounts the stage at the same current line.
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.locator("[data-testid='story-surface'][data-layout='phone']")).toBeVisible();
    await expect.poll(leads).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("immersive-clue-390.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(page.locator("[data-testid='story-surface'][data-layout='phone']")).toHaveCount(0);
    await switchView(page, false);
    await loaded(page.getByRole("region", { name: "这一局的记录" }).getByTestId("clue-cue").getByRole("img", { name: "柜台下的血迹" }));

    // The GM sees the private clue's illustration in the whisper thread and the seat's clue list.
    await openPanel(page, "私信");
    await page.getByRole("radiogroup", { name: "和谁的私信" }).getByRole("radio", { name: "方小满" }).click();
    await loaded(page.getByTestId("whisper-reveal").filter({ hasText: "沈宅的风灯" }).locator("[data-testid='clue-attachment'] > img"));
    await openPanel(page, "GM");
    await page.getByRole("button", { name: "方小满的操作" }).click();
    await page.getByRole("menuitem", { name: "查看人物文档和线索" }).click();
    const sheet = page.getByRole("dialog", { name: "方小满" });
    const known = sheet.getByRole("list", { name: "线索" });
    await loaded(known.getByTestId("clue-attachment").getByRole("img", { name: "沈宅的风灯" }));
    await loaded(known.getByTestId("clue-attachment").getByRole("img", { name: "柜台下的血迹" }));
    await page.screenshot({ path: testInfo.outputPath("gm-knowledge.png") });
    await sheet.getByRole("button", { name: "关闭" }).click();

    // The player who received it sees the same illustration in their notebook and private messages.
    const invite: { url: string } = await (await request.post(`${endpoint}/seats/${fangSeat.id}/invites`, { data: {} })).json();
    const guest = await guestContext.newPage();
    const guestErrors = watchErrors(guest);
    await guest.goto(new URL(invite.url).pathname);
    await guest.getByLabel("你的名字").fill("小满访客");
    await guest.getByRole("button", { name: "加入对局" }).click();
    await guest.waitForURL(new RegExp(`/play/${gameId}$`));
    await readToLatest(guest, gameId);
    await openPanel(guest, "自由笔记本");
    const reveals = guest.getByRole("region", { name: "GM 透露" });
    const toggle = reveals.getByRole("button", { name: /GM 透露/ });

    if (await toggle.getAttribute("aria-expanded") !== "true") await toggle.click();
    await loaded(reveals.getByTestId("notebook-clue").filter({ hasText: "沈宅的风灯" }).locator("[data-testid='clue-attachment'] > img"));
    await guest.screenshot({ path: testInfo.outputPath("player-notebook.png") });
    await openPanel(guest, "私信");
    await loaded(guest.getByTestId("whisper-reveal").filter({ hasText: "沈宅的风灯" }).locator("[data-testid='clue-attachment'] > img"));
    expect(guestErrors).toEqual([]);
    expect(errors).toEqual([]);
  } finally {
    await guestContext.close();
    await request.delete(endpoint);
  }
});

/** Collect the staged roll with this reason; another queued roll may take the stage right after it. */
async function collectStagedRoll(page: Page, reason: string) {
  const staged = page.getByTestId("roll-stage").filter({ hasText: reason });
  await expect(staged).toBeVisible();
  await expect(staged).toHaveAttribute("data-phase", "revealed");
  await staged.click();
  await expect(staged).toHaveCount(0);
}

test("Queued checks are rolled in order: the player's prompt first, then the AI seat's roll, each on the roll stage", async ({ baseURL, browser, page, request }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const errors = watchErrors(page);
  const { endpoint, gameId, maSeat, fangSeat } = await openTable(request);
  const guestContext = await browser.newContext({ baseURL, viewport: { width: 1440, height: 900 } });

  try {
    const invite: { url: string } = await (await request.post(`${endpoint}/seats/${fangSeat.id}/invites`, { data: {} })).json();
    const guest = await guestContext.newPage();
    const guestErrors = watchErrors(guest);
    await guest.goto(new URL(invite.url).pathname);
    await guest.getByLabel("你的名字").fill("小满访客");
    await guest.getByRole("button", { name: "加入对局" }).click();
    await guest.waitForURL(new RegExp(`/play/${gameId}$`));
    await page.goto(`/play/${gameId}`);
    await readToLatest(page, gameId);
    await readToLatest(guest, gameId);

    // One ruling needs two checks: the player's is asked first and the AI seat's queues behind it.
    const check = { formula: "1d20+2", target: 13 };
    expect((await request.post(`${endpoint}/roll-requests`, { data: { ...check, seat_id: fangSeat.id, reason: "潜行" } })).ok()).toBe(true);
    const second = await request.post(`${endpoint}/roll-requests`, { data: { ...check, seat_id: maSeat.id, reason: "望风" } });
    expect(second.ok()).toBe(true);
    const queued: { pending_roll: { seat_id: string } | null } = await second.json();
    expect(queued.pending_roll?.seat_id).toBe(fangSeat.id);

    // The table offers only the roll at the head of the queue: the player's own prompt, mirrored on the GM's dock.
    const prompt = guest.getByRole("region", { name: "轮到你掷骰" });
    const rollButton = prompt.getByRole("button", { name: "掷 1d20+2", exact: true });
    await expect(rollButton).toBeVisible();
    await expect(prompt).toContainText("潜行");
    await expect(page.locator("[data-testid='roll-prompt'][data-mode='gm']")).toContainText("潜行");
    await expect(page.getByTestId("roll-prompt")).toHaveCount(1);
    await guest.screenshot({ path: testInfo.outputPath("queued-roll-player-prompt.png") });

    // The player rolls; the worker then rolls for the AI seat without the GM continuing, and both play in order.
    await rollButton.click();
    await Promise.all([collectStagedRoll(guest, "潜行"), collectStagedRoll(page, "潜行")]);
    await Promise.all([collectStagedRoll(guest, "望风"), collectStagedRoll(page, "望风")]);

    for (const view of [page, guest]) {
      const cards = view.getByRole("region", { name: "这一局的记录" }).getByTestId("roll-result");
      await expect(cards.filter({ hasText: "潜行" })).toBeVisible();
      await expect(cards.filter({ hasText: "望风" })).toBeVisible();
      await expect(view.getByTestId("roll-prompt")).toHaveCount(0);
    }

    const settled: { pending_roll: unknown } = await (await request.get(endpoint)).json();
    expect(settled.pending_roll).toBeNull();
    const record: { events: { kind: string; author_seat_id: string | null }[] } = await (await request.get(`${endpoint}/events`)).json();
    expect(record.events.filter((event) => event.kind === "roll").map((event) => event.author_seat_id)).toEqual([fangSeat.id, maSeat.id]);
    await page.screenshot({ path: testInfo.outputPath("queued-rolls-settled.png") });
    expect(guestErrors).toEqual([]);
    expect(errors).toEqual([]);
  } finally {
    await guestContext.close();
    await request.delete(endpoint);
  }
});
