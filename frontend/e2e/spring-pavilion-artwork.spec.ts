import { expect, test, type Locator } from "@playwright/test";
import type { GameDetail } from "@fireside/api-client";
import { API, collectRollStage, openPanel, readToLatest, sampleVersion, watchErrors } from "./helpers";

interface GameDetailOut {
  id: string;
  seats: { id: string; role: string; name: string; entity_id: string | null }[];
}

interface LobbyOut {
  seats: { entity_id: string; name: string; role: string; avatar: { key: string; face: string } | null }[];
}

interface ModuleBookOut {
  entries: { id: string; name: string; body_markdown: string; has_avatar: boolean; has_image: boolean }[];
  images: Record<string, { key: string; width: number; height: number; face: string }>;
}

interface InviteOut {
  url: string;
}

async function expectImageLoaded(locator: Locator) {
  await expect(locator).toBeVisible();
  await expect
    .poll(async () => locator.evaluate((el) => el instanceof HTMLImageElement && el.complete && el.naturalWidth > 0))
    .toBe(true);
}

for (const [device, viewport, touch] of [
  ["desktop", { width: 1440, height: 900 }, false],
  ["phone", { width: 390, height: 844 }, true],
] as const) {
  test.describe(`Spring Pavilion on ${device}`, () => {
    test.use({ viewport, isMobile: touch, hasTouch: touch, reducedMotion: "reduce" });

    test("The illustrated opening leads to seats and the three NPCs speak under their public names", async ({
      baseURL, browser, page, request,
    }, info) => {
      const errors = watchErrors(page);
      await page.goto("/");
      const card = page.getByTestId("module-card").filter({ hasText: "春风亭·雪夜刀" }).first();
      await expect(card).toContainText("腊月二十，大雪封了白杨镇。");
      const art = card.getByRole("img", { name: "春风亭·雪夜刀 封面" });
      await expectImageLoaded(art);
      const cover = await art.getAttribute("src");
      expect(cover).toMatch(/\/stage-/);
      await card.screenshot({ path: info.outputPath("card.png") });
      await card.getByRole("button", { name: "安装并开一局" }).or(card.getByRole("link", { name: "开一局", exact: true })).click();
      await page.waitForURL(/\/play\/new\//);
      const article = page.getByRole("article", { name: "玩家扉页" });
      const hero = article.getByRole("img", { name: "春风亭·雪夜刀 封面" });
      await expectImageLoaded(hero);
      await expect(hero).toHaveAttribute("src", cover!);
      await expect(article.getByRole("heading", { name: "今晚谁来访" })).toBeVisible();
      await expect(article).not.toContainText(/杀手|杜知礼|老鹞|寒江剑|生死帖/);
      await page.screenshot({ path: info.outputPath("opening.png") });

      const figures = article.locator("figure[data-testid='document-image'] img");
      await expect(figures).toHaveCount(2);

      for (const figure of await figures.all()) {
        await figure.scrollIntoViewIfNeeded();
        await expectImageLoaded(figure);
      }

      await article.getByRole("link", { name: "选择角色" }).click();
      await page.getByRole("button", { name: "查看 方小满" }).click();
      await expectImageLoaded(page.getByTestId("character-portrait"));
      await page.screenshot({ path: info.outputPath("seats.png") });
      await page.getByRole("button", { name: "查看 马长顺" }).click();
      await page.getByRole("radio", { name: "留给朋友" }).click();
      await page.getByRole("button", { name: "查看 GM" }).click();
      await page.getByRole("radio", { name: "由我担任" }).click();
      await page.getByRole("button", { name: "开始这一局" }).click();
      await page.waitForURL(/\/play\/gam_/);
      const id = new URL(page.url()).pathname.split("/").at(-1)!;
      const endpoint = `${API}/games/${id}`;
      const guest = await browser.newContext({ baseURL, viewport, isMobile: touch, hasTouch: touch, reducedMotion: "reduce" });

      try {
        const game: GameDetail = await (await request.get(endpoint)).json();
        const seat = game.seats.find((s) => s.name === "马长顺")!;
        const invite: InviteOut = await (await request.post(`${endpoint}/seats/${seat.id}/invites`, { data: {} })).json();
        const table = await guest.newPage();
        const guestErrors = watchErrors(table);
        await table.goto(new URL(invite.url).pathname);
        await table.getByLabel("你的名字").fill("老马");
        await table.getByRole("button", { name: "加入对局" }).click();
        await table.waitForURL(`**/play/${id}`);
        const book: ModuleBookOut = await (await request.get(`${endpoint}/book`)).json();
        await readToLatest(table, id);
        await table.getByRole("button", { name: "进入沉浸视图" }).click();
        const stage = table.getByRole("region", { name: "此刻的场景" });
        const story = table.getByRole("region", { name: "此刻的故事" });

        for (const [label, speaker, doc, speech] of [
          ["guard", "赵四", "赵四", "冯掌柜，今晚这店我们包了。"],
          ["carter", "皮货伙计", "杀手手下", "掌柜的吩咐，叫我来一趟。"],
          ["shen", "沈先生", "沈平", "你还活着。好。坐，别站在门口挡风。"],
        ]) {
          if (label !== "carter") {
            const place = label === "shen" ? "沈宅" : "春风亭";
            const image = label === "shen" ? "沈宅·正堂暖炕病室" : undefined;
            expect((await request.post(`${endpoint}/scene`, { data: { title: place, place, image, members: [seat.id] } })).ok()).toBe(true);
          }

          const voiced = await request.post(`${endpoint}/npc-lines`, { data: { name: speaker, speech } });
          expect(voiced.ok()).toBe(true);
          const view: GameDetail = await voiced.json();
          const entry = book.entries.find((e) => e.name === doc)!;
          const portrait = view.images[entry.id];
          const frame = portrait.stage_frame!;
          const actor = stage.getByRole("img", { name: speaker, exact: true });
          await expect(actor).toHaveAttribute("src", `${API}/media/img/${portrait.key}/stage-${frame.x}-${frame.y}-${frame.width}-${frame.height}.webp`);
          await expectImageLoaded(actor);
          await expect(story).toContainText(speech);
          await expect(table.locator("body")).not.toContainText(/杀手手下|老鹞|寒江剑/);
          await readToLatest(table, id);
          expect(await table.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
          await table.screenshot({ path: info.outputPath(`${label}.png`) });
        }

        expect(guestErrors).toEqual([]);
        expect(errors).toEqual([]);
      } finally {
        await guest.close();
        await request.delete(endpoint);
      }
    });
  });
}

test("Spring Pavilion renders bundled portraits, location scenes, GM book art, fallbacks, and viewer-scoped visibility", async ({
  baseURL,
  browser,
  page,
  request,
}) => {
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);
  const lobby: LobbyOut = await (await request.get(`${API}/module-versions/${versionId}/lobby`)).json();
  const lobbyByName = new Map(lobby.seats.map((seat) => [seat.name, seat]));
  const maLobby = lobbyByName.get("马长顺");
  const fangLobby = lobbyByName.get("方小满");

  if (!maLobby?.avatar || !fangLobby?.avatar) {
    throw new Error("Expected bundled Spring Pavilion portraits in lobby");
  }

  // 1. Lobby spotlight and lineup pips render tuned character portraits.
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/play/new/${versionId}#seats`);
  await expect(page.getByRole("button", { name: "开始这一局" })).toBeVisible();

  await page.getByRole("button", { name: "查看 马长顺", exact: true }).click();
  const spotlightImg = page.locator(`img[data-testid='character-portrait'][src*="/api/v1/media/img/${maLobby.avatar.key}/stage-"]`);
  await expectImageLoaded(spotlightImg);
  const maPipImg = page.locator(`img[src*="/api/v1/media/img/${maLobby.avatar.key}/${maLobby.avatar.face}.webp"]`);
  await expectImageLoaded(maPipImg);

  await page.getByRole("button", { name: "查看 方小满", exact: true }).click();
  const fangSpotlightImg = page.locator(`img[data-testid='character-portrait'][src*="/api/v1/media/img/${fangLobby.avatar.key}/stage-"]`);
  await expectImageLoaded(fangSpotlightImg);
  const fangPipImg = page.locator(`img[src*="/api/v1/media/img/${fangLobby.avatar.key}/${fangLobby.avatar.face}.webp"]`);
  await expectImageLoaded(fangPipImg);

  // 2. Open a human-GM game with 马长顺 (AI, on scene) and 方小满 (open -> claimed by guest, kept away).
  const detail: GameDetailOut = await (
    await request.post(`${API}/module-versions/${versionId}/games`, {
      data: {
        seats: [
          { occupant: "me", role: "gm" },
          { entity_id: maLobby.entity_id, occupant: "ai" },
          { entity_id: fangLobby.entity_id, occupant: "open" },
        ],
      },
    })
  ).json();

  const gameId = detail.id;
  const maSeat = detail.seats.find((seat) => seat.name === "马长顺");
  const fangSeat = detail.seats.find((seat) => seat.name === "方小满");

  if (!maSeat || !fangSeat) throw new Error("Expected 马长顺 and 方小满 seats");

  const guestContext = await browser.newContext({ baseURL, viewport: { width: 1440, height: 900 } });

  try {
    const book: ModuleBookOut = await (await request.get(`${API}/games/${gameId}/book`)).json();
    const bookByName = new Map(book.entries.map((entry) => [entry.name, entry]));
    const springDoc = bookByName.get("春风亭");
    const shenDoc = bookByName.get("沈宅");
    const pavilionDoc = bookByName.get("镇街与旧木长亭");

    if (!springDoc || !shenDoc || !pavilionDoc) throw new Error("Expected bundled location docs in GM book");

    const altKeyOf = (markdown: string): string => {
      const match = /!\[[^\]]*\]\(asset:(med_[A-Za-z0-9_-]+)\)/.exec(markdown);

      if (!match) throw new Error("Expected standalone body image in location doc");
      const view = book.images[match[1]];

      if (!view) throw new Error(`Missing ImageView for ${match[1]}`);

      return view.key;
    };

    const springAltKey = altKeyOf(springDoc.body_markdown);
    const shenAltKey = altKeyOf(shenDoc.body_markdown);
    const pavilionAltKey = altKeyOf(pavilionDoc.body_markdown);

    // Put only 马长顺 on scene (方小满 is away) and open on Spring Pavilion's default image.
    expect(
      (
        await request.post(`${API}/games/${gameId}/scene`, {
          data: { title: "春风亭大堂", time: "一更", place: springDoc.id, members: [maSeat.id] },
        })
      ).ok(),
    ).toBe(true);

    // Two illustrated NPCs and an unnamed passerby speak before 马长顺 rolls.
    expect(
      (await request.post(`${API}/games/${gameId}/npc-lines`, { data: { name: "杜知礼", speech: "借过，外头雪大。" } })).ok(),
    ).toBe(true);
    expect(
      (await request.post(`${API}/games/${gameId}/npc-lines`, { data: { name: "赵四", speech: "今晚这店我们包了。" } })).ok(),
    ).toBe(true);
    expect(
      (await request.post(`${API}/games/${gameId}/npc-lines`, { data: { name: "过路人", speech: "店里还有座吗？" } })).ok(),
    ).toBe(true);
    expect(
      (await request.post(`${API}/games/${gameId}/gm-rolls`, { data: { actor: "马长顺", formula: "1d20", reason: "察觉", target: 12 } })).ok(),
    ).toBe(true);

    // 3. Desktop Story Table checks as GM (reading mode stays unobstructed without backdrop or standing portrait).
    await page.goto(`/play/${gameId}`);

    await expect(page.getByTestId("table-backdrop")).toHaveCount(0);
    await expect(page.getByTestId("table-portrait")).toHaveCount(0);

    // Cast list shows 马长顺's tuned face crop.
    const maCastImg = page.getByTestId("cast-row").filter({ hasText: "马长顺" }).locator("[data-testid='avatar'] > img");
    await expectImageLoaded(maCastImg);
    await expect(maCastImg).toHaveAttribute(
      "src",
      new RegExp(`/api/v1/media/img/${maLobby.avatar.key}/${maLobby.avatar.face}\\.webp$`),
    );

    // Named characters use their portraits. An improvised speaker gets the initial fallback.
    const duLine = page.locator("[data-kind='speech']").filter({ hasText: "借过，外头雪大。" });
    await expectImageLoaded(duLine.locator("[data-testid='speaker-cue'] [role='img'] > img"));

    const zhaoLine = page.locator("[data-kind='speech']").filter({ hasText: "今晚这店我们包了。" });
    await expectImageLoaded(zhaoLine.locator("[data-testid='speaker-cue'] [role='img'] > img"));
    const passerby = page.locator("[data-kind='speech']").filter({ hasText: "店里还有座吗？" });
    await expect(passerby.locator("[data-testid='speaker-cue'] [role='img'] [data-testid='avatar-char']")).toHaveText("过");
    await expect(passerby.locator("[data-testid='speaker-cue'] [role='img'] > img")).toHaveCount(0);

    // The GM opens with an unread roll: collapse its dice stage into the feed card first.
    await collectRollStage(page);

    // RollCard shows 马长顺's face avatar.
    const rollAvatar = page.getByTestId("roll-result").filter({ hasText: "察觉" }).locator("[role='img'] > img");
    await expectImageLoaded(rollAvatar);
    await expect(rollAvatar).toHaveAttribute(
      "src",
      new RegExp(`/api/v1/media/img/${maLobby.avatar.key}/${maLobby.avatar.face}\\.webp$`),
    );

    // Character card modal in GM desk renders full portrait and face avatar.
    await openPanel(page, "GM");
    await page.getByRole("button", { name: "马长顺的操作" }).click();
    await page.getByRole("menuitem", { name: "查看人物文档和线索" }).click();
    const sheetDialog = page.getByRole("dialog", { name: "马长顺" });
    await expectImageLoaded(sheetDialog.getByTestId("card-avatar").locator("img"));
    await sheetDialog.getByRole("button", {name:"原生外观"}).click();
    await expectImageLoaded(sheetDialog.locator("[data-testid='sheet-portrait'] > img"));
    await expectImageLoaded(sheetDialog.locator("[data-testid='sheet-head'] [data-testid='avatar'] > img"));
    await sheetDialog.getByRole("button", { name: "关闭" }).click();

    // GM Book renders the standalone alternate body images inside all 3 location documents.
    await openPanel(page, "模组");

    for (const [docLabel, key] of [
      ["地点 / 春风亭", springAltKey],
      ["地点 / 沈宅", shenAltKey],
      ["地点 / 镇街与旧木长亭", pavilionAltKey],
    ] as const) {
      const entry = page.getByTestId("book-entry").filter({ hasText: docLabel }).first();
      await entry.locator("summary").click();
      const bodyImg = entry.locator("figure[data-testid='document-image'] img");
      await expectImageLoaded(bodyImg);
      await expect(bodyImg).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${key}/medium\\.webp$`));
    }

    // 4. Enter immersive view and switch scenes through all 3 alternate body images using the GM scene controls.
    await page.getByRole("button", { name: "进入沉浸视图" }).click();
    const backdrop = page.locator("[data-testid='table-backdrop-img']:not([data-leaving])");
    await expectImageLoaded(backdrop);
    const stagePortrait = page.getByTestId("immersive-stage-portrait");
    await expectImageLoaded(stagePortrait);
    await expect(stagePortrait).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${maLobby.avatar.key}/stage-`));

    await openPanel(page, "GM");
    await page.getByRole("button", { name: /^切换场景/ }).click();

    await page.getByRole("combobox", { name: "场景配图（可选）" }).click();
    await page.getByRole("option", { name: /春风亭·打斗后的大堂/ }).click();
    await page.getByRole("button", { name: "更新场景" }).click();
    await expect(backdrop).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${springAltKey}/medium\\.webp$`));
    await expectImageLoaded(backdrop);

    await page.getByRole("combobox", { name: "场景地点" }).click();
    await page.getByRole("option", { name: /沈宅/ }).click();
    await page.getByRole("combobox", { name: "场景配图（可选）" }).click();
    await page.getByRole("option", { name: /沈宅·正堂暖炕病室/ }).click();
    await page.getByRole("button", { name: "更新场景" }).click();
    await expect(backdrop).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${shenAltKey}/medium\\.webp$`));
    await expectImageLoaded(backdrop);

    await page.getByRole("combobox", { name: "场景地点" }).click();
    await page.getByRole("option", { name: /镇街与旧木长亭/ }).click();
    await page.getByRole("combobox", { name: "场景配图（可选）" }).click();
    await page.getByRole("option", { name: /旧木长亭·悬灯谈判/ }).click();
    await page.getByRole("button", { name: "更新场景" }).click();
    await expect(backdrop).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${pavilionAltKey}/medium\\.webp$`));
    await expectImageLoaded(backdrop);

    // 5. Mobile backdrop renders the active scene/body image and omits standing portrait.
    await page.setViewportSize({ width: 390, height: 844 });
    const mobileBackdrop = page.locator("[data-testid='story-surface'][data-layout='phone'] [data-testid='table-backdrop-img']:not([data-leaving])");
    await expectImageLoaded(mobileBackdrop);
    await expect(mobileBackdrop).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${pavilionAltKey}/medium\\.webp$`));
    await expect(page.getByTestId("table-portrait")).toHaveCount(0);

    // 6. Away guest viewer (方小满) never receives scene backdrop, alternate images, or on-scene cast images.
    const invite: InviteOut = await (await request.post(`${API}/games/${gameId}/seats/${fangSeat.id}/invites`, { data: {} })).json();
    const guestPage = await guestContext.newPage();
    const guestErrors = watchErrors(guestPage);
    await guestPage.goto(new URL(invite.url).pathname);
    await guestPage.getByLabel("你的名字").fill("小满访客");
    await guestPage.getByRole("button", { name: "加入对局" }).click();
    await guestPage.waitForURL(new RegExp(`/play/${gameId}$`));

    await expect(guestPage.getByTestId("table-backdrop-img")).toHaveCount(0);
    await expect(guestPage.locator(`img[src*="${pavilionAltKey}"]`)).toHaveCount(0);
    await expect(guestPage.locator(`img[src*="${shenAltKey}"]`)).toHaveCount(0);
    await expect(guestPage.locator(`img[src*="${springAltKey}"]`)).toHaveCount(0);
    await expect(guestPage.locator(`img[src*="${maLobby.avatar.key}"]`)).toHaveCount(0);

    // Away player still sees their own portrait in their 人物 tab.
    await openPanel(guestPage, "人物");
    await expectImageLoaded(guestPage.getByTestId("card-avatar").locator("img"));
    await guestPage.getByRole("button",{name:"牌桌选项"}).click();
    await guestPage.getByRole("button",{name:"原生外观"}).click();
    const fangSheetPortrait = guestPage.locator("[data-testid='sheet-portrait'] > img");
    await expectImageLoaded(fangSheetPortrait);
    await expect(fangSheetPortrait).toHaveAttribute(
      "src",
      new RegExp(`/api/v1/media/img/${fangLobby.avatar.key}/medium\\.webp$`),
    );
    expect(guestErrors).toEqual([]);

    expect(errors).toEqual([]);
  } finally {
    await guestContext.close();
    await request.delete(`${API}/games/${gameId}`);
  }
});
