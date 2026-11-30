import { expect, test, type Page } from "@playwright/test";
import type { JsonObject } from "@fireside/domain";
import { API, closePanel, DESKTOP, openGame, openPanel, sampleVersion, watchErrors } from "./helpers";

interface SessionPayload {
  token: string;
}

interface GameEvents {
  events: { detail: { roll?: { reason: string; dice: number[] } } }[];
}

interface GameSeats {
  seats: { id: string; name: string; role: "gm" | "player" | "npc"; on_scene: boolean }[];
}

const story = (page: Page) => page.getByRole("region", { name: "这一局的记录" });
const seatRow = (page: Page, name: string) => page.locator(".table-seat").filter({ hasText: name });
const presentSection = (page: Page) => page.locator(".fs-panel-section").filter({ has: page.getByRole("heading", { name: "在场", exact: true }) });

test("Install a sample to play with AI, write a note and whisper to the GM", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "全部冒险", exact: true })).toBeVisible();
  const cardAction = page.getByRole("button", { name: "安装并开一局" }).or(page.getByRole("link", { name: "开一局", exact: true }));
  const card = page.getByRole("article").filter({ hasText: "春风亭·雪夜刀" }).filter({ has: cardAction }).first();
  await card.getByRole("button", { name: "安装并开一局" }).or(card.getByRole("link", { name: "开一局" })).click();
  await page.waitForURL(/\/play\/new\//);
  await page.getByRole("button", { name: "查看 白小楼", exact: true }).click();
  await page.getByRole("radiogroup", { name: "白小楼由谁来" }).getByRole("radio", { name: "由我扮演", exact: true }).click();
  await page.getByRole("button", { name: "开始这一局" }).click();
  await page.waitForURL(/\/play\/gam_/);

  await expect(story(page).locator(".fs-narration p").first()).toHaveText(/\S+/);
  await expect(page.getByRole("tab", { name: "模组" })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "GM", exact: true })).toHaveCount(0);

  await openPanel(page, "人物文档");
  await expect(page.getByRole("region", { name: "白小楼的人物文档" }).getByRole("heading", { name: "正文", exact: true })).toBeVisible();
  const before = await story(page).locator(".table-feed > *").count();
  await page.getByRole("textbox", { name: "白小楼说" }).fill("燕十三，你为何坐在亭里？");
  await page.getByRole("button", { name: "发送" }).click();
  await expect(story(page).getByText("燕十三，你为何坐在亭里？")).toBeVisible();
  await expect.poll(() => story(page).locator(".table-feed > *").count(), { timeout: 20_000 }).toBeGreaterThan(before + 1);

  await openPanel(page, "我所知");
  await expect(page.getByRole("region", { name: "本人所知" })).toBeVisible();
  await openPanel(page, "自由笔记本");
  await page.getByRole("button", {name:"编辑笔记"}).click();
  await page.getByLabel("笔记正文").fill("后院门从里面闩着。");
  await page.getByRole("button", {name:"保存笔记"}).click();
  await expect(page.getByText("后院门从里面闩着。")).toBeVisible();
  await expect(page.locator(".fs-note-paper")).toHaveCSS("color", "rgb(42, 34, 22)");

  await openPanel(page, "私信");
  await page.getByLabel("私信内容").fill("我能看一眼桌上的刀鞘吗？");
  await page.locator(".fs-whisper__input").getByRole("button", { name: "发送" }).click();
  await expect(page.getByText("我能看一眼桌上的刀鞘吗？")).toBeVisible();
  await expect(story(page).getByText("我能看一眼桌上的刀鞘吗？")).toHaveCount(0);

  await page.reload();
  await expect(story(page).getByText("燕十三，你为何坐在亭里？")).toBeVisible();
  expect(errors).toEqual([]);
});

test("Seat changes clear previous private messages and limit trace access @consumer", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();
  const errors = watchErrors(host);
  await openGame(host, versionId, { "柳残阳": "me", "白小楼": "open" });
  await expect(host.getByRole("button", { name: "调用记录" })).toHaveCount(0);

  await openPanel(host, "座位");
  await seatRow(host, "白小楼").getByRole("button", { name: "邀请朋友" }).click();
  await friend.goto(await host.getByLabel("邀请链接").inputValue());
  await friend.getByLabel("你的名字").fill("小林");
  await friend.getByRole("button", { name: "加入对局" }).click();
  await friend.waitForURL(/\/play\/gam_/);
  await openPanel(friend, "私信");
  await friend.getByLabel("私信内容").fill("这句只给 GM。");
  await friend.locator(".fs-whisper__input").getByRole("button", { name: "发送" }).click();
  await expect(friend.getByText("这句只给 GM。")).toBeVisible();

  await host.getByRole("button", { name: "柳残阳由谁来" }).click();
  await host.getByRole("menuitem", { name: "交给 AI" }).click();
  await expect(host.getByRole("button", { name: "调用记录" })).toBeVisible();
  await openPanel(host, "私信");
  await expect(host.getByText("这句只给 GM。").first()).toBeVisible();

  await openPanel(host, "座位");
  await host.getByRole("button", { name: "苏晚晴由谁来" }).click();
  await host.getByRole("menuitem", { name: "由我扮演" }).click();
  await expect(host.getByRole("textbox", { name: "苏晚晴说" })).toBeVisible();
  await openPanel(host, "私信");
  await expect(host.getByLabel("私信内容")).toBeVisible();
  await expect(host.getByText("这句只给 GM。")).toHaveCount(0);
  await expect(host.getByRole("button", { name: "调用记录" })).toHaveCount(0);
  expect(errors).toEqual([]);
  await hostContext.close();
});

test("An invited player joins, rolls and receives clues from the human GM @consumer", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();
  const hostErrors = watchErrors(host);
  const friendErrors = watchErrors(friend, [/403 GET .*\/api\/v1\/worlds$/]);
  await openGame(host, versionId, { GM: "me", "白小楼": "open" });

  await openPanel(host, "座位");
  await seatRow(host, "白小楼").getByRole("button", { name: "邀请朋友" }).click();
  const link = await host.getByLabel("邀请链接").inputValue();

  await friend.goto(link);
  await friend.getByLabel("你的名字").fill("小林");
  await friend.getByRole("button", { name: "加入对局" }).click();
  await friend.waitForURL(/\/play\/gam_/);
  await expect(friend.getByRole("textbox", { name: "白小楼说" })).toBeVisible();
  await expect(seatRow(host, "白小楼")).toContainText("小林");

  await friend.goto("/worlds");
  await friend.waitForURL(/\/play\/gam_/);

  const denied = await friend.evaluate(async () => {
    const session = Object.values({ ...sessionStorage }).find((value) => value.includes("token"));
    const stored: SessionPayload | null = session ? JSON.parse(session) : null;
    const token = stored ? stored.token : "";

    return (await fetch("/api/v1/worlds", { headers: { Authorization: `Bearer ${token}` } })).status;
  });

  expect(denied).toBe(403);

  await friend.getByRole("textbox", { name: "白小楼说" }).fill("我去看看后院的门闩。");
  await friend.getByRole("button", { name: "发送" }).click();
  await expect(host.getByRole("region", { name: "这一局的记录" }).getByText("我去看看后院的门闩。")).toBeVisible();

  await openPanel(host, "GM");
  await host.getByRole("button", { name: "扮演路人" }).click();
  await host.getByLabel("署名").fill("店小二");
  await host.getByLabel("台词", { exact: true }).fill("檐下还有一盏灯。");
  await host.getByRole("button", { name: "提交" }).click();
  await expect(story(host).getByText("檐下还有一盏灯。")).toBeVisible();

  await host.getByRole("button", { name: "本局计算器" }).click();
  await host.getByLabel("算式").fill("result = 6 + 3");
  await host.getByLabel("原因").fill("估算行路耗时");
  await host.getByRole("button", { name: "提交" }).click();
  await expect(host.getByRole("dialog", { name: "本局计算器" })).toHaveCount(0);
  await host.getByRole("button", { name: "编辑笔记" }).first().click();
  await host.getByLabel("笔记正文").fill("## 进度\n- 雪停之前 [1/4]：天亮燕十三离开");
  await host.getByRole("button", { name: "保存笔记" }).click();
  await expect(host.getByText("雪停之前 [1/4]：天亮燕十三离开")).toBeVisible();

  await host.getByRole("button", { name: "白小楼的操作" }).click();
  await host.getByRole("menuitem", { name: "请掷骰" }).click();
  await host.getByLabel("为了什么").fill("察看门闩");
  await host.getByLabel("骰式", { exact: true }).fill("1d8");
  await host.getByRole("button", { name: "发出请求" }).click();
  await expect(friend.getByText("GM 请你掷骰")).toBeVisible();
  await friend.getByRole("button", { name: /^掷 / }).click();
  await expect(story(friend).locator(".table-roll, [class*=roll]").filter({ hasText: "察看门闩" }).first()).toBeVisible();
  const gameId = new URL(friend.url()).pathname.split("/").at(-1);

  const record: GameEvents = await (await request.get(`${API}/games/${gameId}/events`)).json();

  const roll = record.events.find(event => event.detail.roll?.reason === "察看门闩")?.detail.roll;
  expect(roll?.dice).toHaveLength(1);
  await expect(story(friend).getByRole("img", { name: `D8，${String(roll?.dice[0])} 点` })).toBeVisible();

  await host.getByRole("button", { name: "白小楼的操作" }).click();
  await host.getByRole("menuitem", { name: "透露信息" }).click();
  await host.getByLabel("标题").fill("窗台无雪");
  await host.getByLabel("内容").fill("窗台上的积雪像是被袖风扫净的。");
  await host.getByRole("button", { name: "透露", exact: true }).click();
  await openPanel(friend, "我所知");
  await expect(friend.getByRole("heading", { name: "窗台无雪" })).toBeVisible();
  const revealed = friend.locator(".fs-know__item.is-revealed").filter({ hasText: "窗台无雪" });
  await expect(revealed).toBeVisible();
  await expect(revealed.locator("p").first()).toHaveCSS("color", "rgb(42, 34, 22)");
  await closePanel(friend);

  await openPanel(host, "座位");
  await host.getByRole("button", { name: "白小楼由谁来" }).click();
  await host.getByRole("menuitem", { name: "交给 AI" }).click();
  await expect(friend.getByRole("heading", { name: "这个座位换人了" })).toBeVisible({ timeout: 20_000 });

  await openPanel(host, "GM");
  await host.getByRole("button", { name: "结束这一局" }).click();
  await host.getByRole("button", { name: "结束这一局" }).last().click();
  await expect(host.getByRole("textbox", { name: "GM 说" })).toHaveCount(0);
  await expect(host.getByRole("heading", { name: "这一局结束了" }).or(host.getByText("这一局结束了").first())).toBeVisible();
  await expect(host.locator(".fs-ended--recap .fs-ended__mark")).toHaveText("终");

  expect(hostErrors).toEqual([]);
  expect(friendErrors.filter((line) => !/40[13] GET .*\/games\//.test(line))).toEqual([]);
  await hostContext.close();
});

test("Page back from the latest story records to older events", async ({ page, request }) => {
  const versionId = await sampleVersion(request);
  const url = await openGame(page, versionId, { GM: "me" });
  const gameId = url.split("/").at(-1) ?? "";

  for (let index = 0; index < 505; index += 1) {
    const posted = await request.post(`${API}/games/${gameId}/narration`, { data: { text: `第 ${String(index)} 段。`, client_key: `line-${String(index)}` } });
    expect(posted.ok()).toBe(true);
  }

  await page.reload();
  await expect(story(page).getByText("第 504 段。")).toBeVisible();
  await expect(story(page).getByText("第 0 段。", { exact: true })).toBeHidden();
  await page.getByRole("button", { name: "查看更早的记录" }).click();
  await expect(story(page).getByText("第 0 段。", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "查看更早的记录" })).toHaveCount(0);
});

test("Scene presence, secret rolls and out-of-character discussion keep their audiences @consumer", async ({ page: friend, browser, request }) => {
  const version = await sampleVersion(request);
  const host = await browser.newPage(DESKTOP);

  try {
    const url = await openGame(host, version, {GM: "me", "白小楼": "open"});
    const id = new URL(url).pathname.split("/").at(-1)!;

    const action = async (route: string, body: JsonObject) => {
      const response = await request.post(`${API}/games/${id}/${route}`, {data: body});
      expect(response.ok(), await response.text()).toBe(true);
    };

    await openPanel(host, "座位");
    await seatRow(host, "白小楼").getByRole("button", {name:"邀请朋友"}).click();
    await friend.goto(await host.getByLabel("邀请链接").inputValue());
    await friend.getByLabel("你的名字").fill("阿晴");
    await friend.getByRole("button", { name: "加入对局" }).click();
    await friend.waitForURL(/\/play\/gam_/);
    const game: GameSeats = await (await request.get(`${API}/games/${id}`)).json();
    const friendSeat = game.seats.find(s => s.name === "白小楼")!.id;
    const others = game.seats.filter(s => s.role === "player" && s.id !== friendSeat).map(s => s.id);
    await action("scene", {title:"庭院", members:others});
    await action("narration", {text:"庭院的雪封住了窗台。"});
    await action("scene", {title:"灯塔", members:[...others, friendSeat]});
    await action("narration", {text:"塔顶出现一盏红灯。"});
    await expect(story(friend).getByText("塔顶出现一盏红灯。")).toBeVisible();
    await expect(story(host).getByText("庭院的雪封住了窗台。")).toBeVisible();
    await expect(story(friend).getByText("庭院的雪封住了窗台。")).toHaveCount(0);
    await action("gm-rolls", {actor:"守灯人", formula:"1d6", target:4, reason:"暗中察看门闩", secret:true});
    await expect(story(host).getByText("暗中察看门闩")).toBeVisible();
    await expect(story(friend).getByText("GM 在帷幕后掷了骰。")).toBeVisible();
    await expect(story(friend).getByText("暗中察看门闩")).toHaveCount(0);
    await action("pace", {pace:"paused"});
    await openPanel(friend, "场外讨论");
    await friend.getByLabel("场外消息").fill("暂停时可以商量规则吗？");
    await friend.getByRole("region", {name:"场外讨论"}).getByRole("button", {name:"发送"}).click();
    await openPanel(host, "场外讨论");
    await expect(host.getByText("暂停时可以商量规则吗？")).toBeVisible();
    await friend.reload();
    await openPanel(friend, "场外讨论");
    await expect(friend.getByText("暂停时可以商量规则吗？")).toBeVisible();
    await expect(story(host).getByText("暂停时可以商量规则吗？")).toHaveCount(0);
  } finally { await host.close(); }
});

test("Players and an observing owner count only present scene members @consumer", async ({ page: player, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();

  try {
    const url = await openGame(host, versionId, { GM: "ai", "柳残阳": "ai", "苏晚晴": "ai", "白小楼": "open" });
    const gameId = new URL(url).pathname.split("/").at(-1)!;
    await openPanel(host, "座位");
    await seatRow(host, "白小楼").getByRole("button", { name: "邀请朋友" }).click();
    await player.goto(await host.getByLabel("邀请链接").inputValue());
    await player.getByLabel("你的名字").fill("同局玩家");
    await player.getByRole("button", { name: "加入对局" }).click();
    await player.waitForURL(new RegExp(`/play/${gameId}$`));
    await expect(player.getByRole("textbox", { name: "白小楼说" })).toBeVisible();

    const game: GameSeats = await (await request.get(`${API}/games/${gameId}`)).json();
    const present = game.seats.filter(seat => seat.role === "gm" || seat.on_scene).length;
    expect(game.seats).toHaveLength(8);
    expect(present).toBe(4);
    expect(game.seats.filter(seat => seat.role === "npc" && !seat.on_scene)).toHaveLength(4);

    const hostCast = presentSection(host);
    await expect(hostCast.locator(".fs-panel-section__meta")).toHaveText("4");
    await expect(hostCast.locator(".fs-cast__row")).toHaveCount(8);
    await expect(hostCast.locator(".fs-cast__row.is-away")).toHaveCount(4);

    const sceneButton = player.getByRole("button", { name: "场景与在场人物", exact: true });

    if (await sceneButton.isVisible()) await sceneButton.click();

    const playerCast = presentSection(player);
    await expect(playerCast.locator(".fs-panel-section__meta")).toHaveText("4");
    await expect(playerCast.locator(".fs-cast__row")).toHaveCount(4);
    await expect(playerCast.locator(".fs-cast__row.is-away")).toHaveCount(0);
  } finally {
    await hostContext.close();
  }
});
