import { expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import type { GameDetail } from "@fireside/api-client";
import { writeFile } from "node:fs/promises";
import { API, readToLatest, sampleVersion, watchErrors } from "./helpers";

/** Send native input through Chromium, with a new contact for each deliberate swipe. */
async function scroll(page: Page, area: Locator, dy: number, touch: boolean) {
  const rect = await area.boundingBox();

  if (!rect) throw new Error("Expected a visible story scroll surface");
  const x = Math.round(rect.x + rect.width * 0.6);
  const y = Math.round(rect.y + rect.height * (dy > 0 ? 0.78 : 0.22));

  if (touch) {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });

    for (let i = 1; i <= 4; i++) {
      await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y: Math.round(y - dy * i / 4) }] });
    }

    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await cdp.detach();
  } else {
    await page.mouse.move(x, y);
    await page.mouse.wheel(0, dy);
  }
}

async function visibleThrough(page: Page, area: Locator, info: TestInfo, label: string) {
  const box = await area.boundingBox();

  if (!box) throw new Error("Expected a visible text box");
  // Sample an empty margin INSIDE the text surface. Hide only the underlying scene for the control exposure.
  const clip = { x: Math.floor(box.x + box.width - 36), y: Math.floor(box.y + box.height / 2), width: 20, height: 9 };
  const shot = { clip, animations: "disabled" as const };
  const withScene = await page.screenshot({ ...shot, path: info.outputPath(`${label}-with-scene.png`) });
  const plate = page.getByTestId("table-backdrop");
  await plate.evaluate((el) => { el.style.visibility = "hidden"; });
  const withoutScene = await page.screenshot({ ...shot, path: info.outputPath(`${label}-without-scene.png`) });
  await plate.evaluate((el) => { el.style.removeProperty("visibility"); });
  expect(withScene.equals(withoutScene), `The background changes the pixels inside ${label}`).toBe(false);
}

for (const touch of [false, true]) {
  const viewport = touch ? { width: 390, height: 844 } : { width: 1440, height: 900 };

  test.describe(`Story scrolling at ${viewport.width}px`, () => {
    test.use({ viewport, isMobile: touch, hasTouch: touch, deviceScaleFactor: touch ? 2 : 1 });

    test("A new gesture crosses the history boundary and returns to the same line", async ({ page, request }, info) => {
      test.setTimeout(75_000);
      const errors = watchErrors(page);
      const version = await sampleVersion(request);
      const game: GameDetail = await (await request.post(`${API}/module-versions/${version}/games`, { data: { seats: [{ occupant: "me", role: "gm" }] } })).json();
      const endpoint = `${API}/games/${game.id}`;
      const read = async (): Promise<GameDetail> => (await request.get(endpoint)).json();
      const history = page.getByRole("region", { name: "这一局的记录" });
      const dialogue = page.getByRole("region", { name: "此刻的故事" });
      const art = page.locator("[data-testid='table-backdrop-img']:not([data-leaving])");
      const draft = "等叩门声停下，我再开口。";
      const anchor = "他把茶杯放在窗边。";
      const gm = page.getByRole("textbox", { name: "GM 说" });
      const settle = () => expect(page.locator("html[data-story-transition]")).toHaveCount(0);

      const settleScene = async () => {
        await expect(art).toHaveCSS("opacity", "1");
        await expect(page.locator("[data-testid='table-backdrop-img'][data-leaving]")).toHaveCount(0);
      };

      try {
        if (touch) await page.addInitScript(() => { localStorage.setItem("fireside.reading-prefs", JSON.stringify({ readSize: "lg" })); });

        for (const [place, speaker] of [["春风亭", "杜知礼"], ["沈宅", "沈平"]]) {
          expect((await request.post(`${endpoint}/scene`, { data: { title: place, place } })).ok()).toBe(true);

          for (let n = 1; n <= 12; n++) {
            expect((await request.post(`${endpoint}/npc-lines`, { data: { name: speaker, speech: `第${n}声更鼓从远处传来。${"雪还没停，他抬手掀开门帘，探头望向街上。".repeat(3)}` } })).ok()).toBe(true);
          }
        }

        expect((await request.post(`${endpoint}/npc-lines`, { data: { name: "沈平", speech: anchor } })).ok()).toBe(true);
        const last = (await read()).last_seq;
        expect((await request.put(`${endpoint}/reading-cursor`, { data: { last_read_seq: last } })).ok()).toBe(true);
        await page.goto(`/play/${game.id}`);
        await expect(history).toContainText(anchor);
        await expect(art).toBeVisible();
        await gm.fill(draft);
        const endArt = await art.getAttribute("src");
        await history.evaluate((el) => { el.scrollTop = 0; });
        await expect(art).not.toHaveAttribute("src", endArt!);
        await settleScene();
        await page.screenshot({ path: info.outputPath("01-history-first-location.png") });
        await visibleThrough(page, history, info, "history-first");

        await history.evaluate((el) => { el.scrollTop = el.scrollHeight - el.clientHeight - 76; });
        await expect(art).toHaveAttribute("src", endArt!);
        await scroll(page, history, 170, touch);
        await expect.poll(() => history.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop)).toBeLessThanOrEqual(2);

        if (!touch) await page.mouse.wheel(0, 8);
        // Pause between separate wheel/trackpad gestures. A tail from the first one must keep history open.
        await page.waitForTimeout(300);
        await expect(history).toBeVisible();
        await settleScene();
        await page.screenshot({ path: info.outputPath("02-history-at-end.png") });
        const mark = history.getByText(anchor, { exact: true });
        const lineY = (await mark.boundingBox())!.y;
        await visibleThrough(page, gm, info, "stream-input");
        await scroll(page, history, 120, touch);
        await expect(dialogue).toBeVisible();
        await settle();
        await expect(dialogue).toContainText(anchor);
        await expect(gm).toHaveValue(draft);
        expect((await read()).last_read_seq).toBe(last);
        await page.screenshot({ path: info.outputPath("03-immersive-short-draft.png") });
        await visibleThrough(page, gm, info, "immersive-input");
        await visibleThrough(page, dialogue, info, "dialogue");

        if (touch) {
          await expect(page.locator("html")).toHaveAttribute("data-read-size", "lg");
          // Keep the composer reachable at the height available above a phone keyboard.
          await gm.focus();
          await page.setViewportSize({ ...viewport, height: 440 });
          await expect(gm).toBeFocused();
          await expect(gm).toBeInViewport();
          const submit = page.getByRole("form", { name: "GM 发言" }).getByRole("button", { name: "发送" });
          await submit.scrollIntoViewIfNeeded();
          await expect(submit).toBeInViewport();
          await expect(gm).toHaveValue(draft);
          await page.screenshot({ path: info.outputPath("phone-large-text-keyboard-height.png") });
          await page.setViewportSize(viewport);
          // Mobile Chrome publishes visualViewport.resize after the layout viewport changes.
          await expect.poll(() => page.evaluate(() => window.visualViewport?.height)).toBe(viewport.height);
          await expect(gm).toBeInViewport();
          await page.evaluate(() => new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => { done(); }))));
        }

        const shortBox = await dialogue.boundingBox();
        const dock = page.locator("[data-testid='story-surface'][data-view='immersive'] > :is([data-testid='story-dock'])");
        const dockBox = await dock.boundingBox();

        // An arrival changes location while the same mounted input still holds the draft.
        expect((await request.post(`${endpoint}/scene`, { data: { title: "春风亭·夜归", place: "春风亭" } })).ok()).toBe(true);
        const longText = "伙计看了一眼窗外的雪地，一字一句道出那晚的经过。".repeat(38);
        expect((await request.post(`${endpoint}/npc-lines`, { data: { name: "过路脚夫", speech: longText } })).ok()).toBe(true);
        await readToLatest(page, game.id);
        await expect(art).not.toHaveAttribute("src", endArt!);
        await expect(dialogue).toContainText(longText);
        await expect(page.getByTestId("immersive-stage-portrait")).toHaveCount(0);
        await expect(gm).toHaveValue(draft);
        await expect.poll(() => dialogue.boundingBox()).toEqual(shortBox);
        await expect.poll(() => dock.boundingBox()).toEqual(dockBox);
        await settleScene();
        await page.screenshot({ path: info.outputPath("04-new-scene-long-dialogue-no-portrait.png") });
        await visibleThrough(page, gm, info, "new-scene-input");
        // One native gesture scrolls the long line. Another scrolls it back to the top, without leaving.
        await scroll(page, dialogue, 64, touch);
        await expect.poll(() => dialogue.evaluate((el) => el.scrollTop)).toBeGreaterThan(5);
        await dialogue.press("Home");
        await expect.poll(() => dialogue.evaluate((el) => el.scrollTop)).toBe(0);
        await expect(dialogue).toBeVisible();
        await page.waitForTimeout(250);
        await scroll(page, dialogue, -70, touch);
        await expect(history).toBeVisible();
        await settle();
        await expect(art).toHaveAttribute("src", endArt!);
        await settleScene();
        await expect.poll(async () => Math.abs((await mark.boundingBox())!.y - lineY)).toBeLessThanOrEqual(2);
        await writeFile(info.outputPath("reading-position.json"), JSON.stringify({
          viewport, input: touch ? "touch" : "wheel", anchor, beforeY: lineY, restoredY: (await mark.boundingBox())!.y,
          selectedSeqAtEntry: last, dialogueBox: shortBox, composerBox: dockBox, draft,
        }, null, 2));
        await page.screenshot({ path: info.outputPath("05-history-restored.png") });
        expect(errors).toEqual([]);
      } finally {
        await request.delete(endpoint);
      }
    });
  });
}
