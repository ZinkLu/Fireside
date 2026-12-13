import { test, expect, type BrowserContext, type Page } from "@playwright/test";
import type { GameDetail } from "@fireside/api-client";
import { API, openPanel, readToLatest, sampleVersion, watchErrors } from "./helpers";

test("Spring Pavilion cards stay live through resize, native view and GM inspection", async ({
  page,
  request,
  browser,
  baseURL,
}, info) => {
  test.setTimeout(100_000);
  await page.setViewportSize({ width: 1440, height: 1900 });
  const version = await sampleVersion(request);
  const path = API + "/module-versions/" + version;
  const lobby: { seats: { name: string; entity_id: string }[] } = await (await request.get(path + "/lobby")).json();
  const players = lobby.seats.filter((s) => ["马长顺", "方小满"].includes(s.name));

  const game: GameDetail = await (
    await request.post(path + "/games", {
      data: {
        seats: [{ role: "gm", occupant: "me" }, ...players.map((s) => ({ entity_id: s.entity_id, occupant: "open" }))],
      },
    })
  ).json();

  const endpoint = API + "/games/" + game.id;
  const guest = await browser.newContext({ baseURL, viewport: { width: 1440, height: 1900 } });
  const other = await browser.newContext({ baseURL, viewport: { width: 1440, height: 1900 } });
  const errors = watchErrors(page);

  const photo = async (viewer: Page, label: string) => {
    const card = viewer.getByTestId("character-card");
    await expect(card.getByTestId("card-avatar").locator("img")).toBeVisible();
    await expect(card).toHaveAttribute("data-tone", "light");
    await expect(card).toHaveCSS("background-image", /linear-gradient.*\/media\/img\/.+medium.webp/);
    await expect(card).toHaveCSS("box-shadow", /inset.*inset/);
    const frame = card.getByTestId("card-frame");
    await expect(frame).toHaveCSS("background-image", /linear-gradient.*\/media\/img\/.+medium.webp/);

    const layers = await card.evaluate(async (node) => {
      const urls = new Set<string>();

      for (const el of [node, ...node.querySelectorAll("*")]) {
        for (const [, url] of getComputedStyle(el).backgroundImage.matchAll(/url\("([^"]+)"\)/g)) urls.add(url);
      }

      for (const url of urls) {
        const image = new Image();
        image.src = url;
        await image.decode();
      }

      return urls.size;
    });

    expect(layers).toBe(3);
    await expect
      .poll(() =>
        card
          .locator("img")
          .first()
          .evaluate((img) => img.complete && img.naturalWidth > 0),
      )
      .toBe(true);
    await viewer.evaluate(() => document.fonts.ready);
    expect(await card.evaluate((node) => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
    expect(await frame.evaluate((node) => node.scrollHeight <= node.clientHeight + 1)).toBe(true);

    if (label.endsWith("phone")) return;
    await card.screenshot({ path: info.outputPath(label + ".png") });
  };

  const set = async (key: string, value: number) => {
    const response = await request.post(endpoint + "/state", { data: { doc: "马长顺", key, value } });
    expect(response.ok()).toBe(true);
  };

  try {
    const assets = game.table_ui?.assets ?? {};
    expect(Object.keys(assets).sort()).toEqual(["card_bg", "card_paper", "ink_divider"]);

    for (const asset of Object.values(assets)) expect(asset.key).toMatch(/^[a-f0-9]{64}$/);
    expect(JSON.stringify(game.table_ui)).not.toContain("med_");
    const ma = game.seats.find((seat) => seat.name === "马长顺");

    if (!ma) throw new Error("Missing player");

    const join = async (context: BrowserContext, id: string, name: string) => {
      const invite: { url: string } = await (
        await request.post(endpoint + "/seats/" + id + "/invites", { data: {} })
      ).json();

      const viewer = await context.newPage();
      const guestErrors = watchErrors(viewer);
      await viewer.goto(new URL(invite.url).pathname);
      await viewer.getByLabel("你的名字").fill(name);
      await viewer.getByRole("button", { name: "加入对局" }).click();
      await viewer.waitForURL("**/play/" + game.id);

      return { viewer, guestErrors };
    };

    const fang = game.seats.find((seat) => seat.name === "方小满");

    if (!fang) throw new Error("Missing player");
    const { viewer, guestErrors } = await join(guest, ma.id, "访客");
    const second = await join(other, fang.id, "行人");
    let sockets = 0;
    viewer.on("websocket", () => {
      sockets++;
    });
    await page.goto("/play/" + game.id);
    await openPanel(page, "GM");

    const inspect = async (name: string) => {
      await page.getByRole("button", { name: name + "的操作" }).click();
      await page.getByRole("menuitem", { name: "查看人物文档和线索" }).click();
    };

    await inspect("方小满");
    await photo(page, "fang-gm");
    await page.getByRole("dialog", { name: "方小满" }).getByRole("button", { name: "关闭", exact: true }).click();
    await inspect("马长顺");
    await openPanel(viewer, "人物");
    const meter = viewer.getByRole("meter");
    await expect(meter).toHaveAttribute("aria-valuenow", "31");
    const original = await meter.elementHandle();
    await viewer.getByText("特性", { exact: true }).click();

    for (const hp of [24, 31]) {
      await set("hp", hp);
      await expect(meter).toHaveAttribute("aria-valuenow", String(hp));
      await expect(page.getByRole("meter")).toHaveAttribute("aria-valuenow", String(hp));
      expect(await original?.evaluate((node) => node.isConnected)).toBe(true);
      await expect(viewer.locator("details[open]").filter({ hasText: "特性" })).toBeVisible();
    }

    await viewer.getByText("特性", { exact: true }).click();
    await set("雪夜声望", 7);
    await expect(viewer.locator('[data-fields="remaining"]')).toContainText("雪夜声望");
    await photo(page, "ma-gm");

    const widths = async (reader: Page, name: string) => {
      for (const width of [220, 320, 460]) {
        await reader.evaluate(
          ({ id, width }) => localStorage.setItem("fireside.table-layout:" + id, JSON.stringify({ leftWidth: width })),
          { id: game.id, width },
        );
        await reader.reload();
        await openPanel(reader, "人物");
        await photo(reader, name + "-" + String(width));
      }
    };

    const phone = async (reader: Page, name: string) => {
      await reader.setViewportSize({ width: 390, height: 844 });
      await openPanel(reader, "人物");
      const drawer = reader.getByRole("dialog", { name: /人物/ });
      await photo(reader, name + "-phone");
      await expect(drawer.getByTestId("card-frame")).toBeInViewport({ ratio: 0.9 });
      await reader.screenshot({ animations: "disabled", path: info.outputPath(name + "-phone.png") });
      await drawer.getByRole("button", { name: "原生外观" }).click();
      await expect(drawer.getByTestId("native-sheet")).toBeVisible();
      await drawer.getByRole("button", { name: "自定义外观" }).click();
      await expect(drawer.getByRole("meter")).toBeVisible();
    };

    await widths(second.viewer, "fang");
    await phone(second.viewer, "fang");
    await widths(viewer, "ma");
    await readToLatest(viewer, game.id);
    const story = viewer.getByRole("region", { name: "这一局的记录" });

    const narration = await request.post(endpoint + "/narration", {
      data: { text: "掌柜拨亮灯芯。\n\n窗外传来马蹄声。", client_key: "card-view-beats" },
    });

    expect(narration.ok()).toBe(true);
    await expect(story).toContainText("掌柜拨亮灯芯。");
    await expect(story).not.toContainText("窗外传来马蹄声。");
    await viewer.getByRole("button", { name: "牌桌选项" }).click();
    await viewer.getByRole("button", { name: "原生外观" }).click();
    await expect(viewer.getByTestId("native-sheet")).toBeVisible();
    await viewer.getByRole("button", { name: "自定义外观" }).click();
    await viewer.keyboard.press("Escape");
    await expect(story).not.toContainText("窗外传来马蹄声。");
    await readToLatest(viewer, game.id);
    await expect(story).toContainText("窗外传来马蹄声。");
    expect((await request.post(endpoint + "/call", { data: { seat_ids: [ma.id] } })).ok()).toBe(true);
    await readToLatest(viewer, game.id);
    const draft = viewer.getByTestId("composer-speech");
    await draft.fill("雪还没停。");
    const before = sockets;
    await draft.evaluate((el) => {
      if (el instanceof HTMLTextAreaElement) el.setSelectionRange(2, 2);
    });
    await viewer.getByRole("button", { name: "牌桌选项" }).click();
    await viewer.getByRole("button", { name: "原生外观" }).click();
    await expect(viewer.getByTestId("native-sheet")).toContainText("雪夜声望");
    await viewer.setViewportSize({ width: 1440, height: 3200 });
    await expect
      .poll(() =>
        viewer
          .getByTestId("sheet-portrait")
          .locator("img")
          .evaluate((img) => img.complete && img.naturalWidth > 0),
      )
      .toBe(true);
    await viewer.getByTestId("native-sheet").screenshot({ path: info.outputPath("ma-native.png") });
    await viewer.getByRole("button", { name: "自定义外观" }).click();
    await viewer.keyboard.press("Escape");
    await expect(draft).toHaveValue("雪还没停。");
    expect(await draft.evaluate((el) => (el instanceof HTMLTextAreaElement ? el.selectionStart : null))).toBe(2);
    expect(sockets).toBe(before);
    await phone(viewer, "ma");
    expect(second.guestErrors).toEqual([]);
    expect(errors).toEqual([]);
    expect(guestErrors).toEqual([]);
  } finally {
    await other.close();
    await guest.close();
    await request.delete(endpoint);
  }
});
