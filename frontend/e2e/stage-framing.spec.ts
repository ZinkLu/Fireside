import { expect, test, type Page } from "@playwright/test";
import type { Entity, GameDetail, MediaAsset, ModuleWorkspace, RuleSystem } from "@fireside/api-client";
import { resolve } from "node:path";
import { API, readToLatest, sampleVersion, watchErrors } from "./helpers";

const desktop = { width: 1440, height: 900 };
const mobile = { width: 390, height: 844 };

async function openEditor(page: Page, moduleId: string, doc: Entity) {
  await page.goto(`/modules/${moduleId}?doc=${doc.id}`);
  await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue(doc.name);
  await page.getByRole("button", { name: "更换头像" }).click();
  await page.getByRole("radio", { name: "舞台取景" }).click();
  const box = page.getByRole("button", { name: "舞台取景框" });
  await expect(box).toBeVisible();

  return box;
}

test("An editor's stage frame reaches character selection and the Story Table", async ({ page, request }, info) => {
  test.setTimeout(120_000);
  const errors = watchErrors(page);
  const base = await sampleVersion(request);
  const archive = await request.get(`${API}/module-versions/${base}/package`);

  const result = await request.post(`${API}/modules/import`, {
    multipart: { file: { name: "Spring.fireside.zip", mimeType: "application/zip", buffer: await archive.body() } },
  });

  expect(result.ok()).toBe(true);
  const ws: ModuleWorkspace = await result.json();
  const docs: Entity[] = await (await request.get(`${API}/worlds/${ws.world.id}/entities`)).json();

  const findDoc = (name: string) => {
    const doc = docs.find((item) => item.name === name);

    if (!doc?.avatar_ref) throw new Error(`Expected illustrated document: ${name}`);

    return doc;
  };

  const ma = findDoc("马长顺");
  const location = findDoc("春风亭");
  const readAsset = async (doc: Entity): Promise<MediaAsset> => (await request.get(`${API}/media/${String(doc.avatar_ref)}`)).json();
  const before = await readAsset(ma);
  const shenFrame = (await readAsset(findDoc("沈平"))).stage_frame;

  if (!shenFrame) throw new Error("Expected Shen Ping's bundled dialogue frame");
  const shenVariant = `stage-${shenFrame.x}-${shenFrame.y}-${shenFrame.width}-${shenFrame.height}.webp`;
  const place = await readAsset(location);
  const gameIds: string[] = [];

  try {
    // Give these NPCs player seats in the imported copy so they can speak at the table.
    for (const name of ["沈平", "杜知礼"]) {
      expect((await request.patch(`${API}/entities/${findDoc(name).id}`, { data: { meta: { seat: "player" } } })).ok()).toBe(true);
    }

    await page.setViewportSize(desktop);
    const nonCharacter = await openEditor(page, ws.module.id, location);
    await expect(nonCharacter).toHaveCSS("left", "0px");
    await expect(nonCharacter).toHaveCSS("top", "0px");
    expect(await nonCharacter.evaluate((el) => el.style.width === "100%" && el.style.height === "100%")).toBe(true);
    await page.screenshot({ path: info.outputPath("editor-location-auto.png") });
    await nonCharacter.press("Shift+ArrowLeft");
    await page.getByRole("button", { name: "保存取景" }).click();
    await expect.poll(async () => (await readAsset(location)).stage_frame?.width).toBeLessThan(place.image!.width);

    const frame = await openEditor(page, ws.module.id, ma);
    await expect(page.getByText("自动取景", { exact: true })).toBeVisible();
    expect(before.stage_frame).toBeNull();
    expect(before.image?.portrait_frame).toBeTruthy();
    await page.screenshot({ path: info.outputPath("editor-standing-auto.png") });

    const handle = (await frame.getByTestId("editor-face-handle").boundingBox())!;
    const corner = { x: handle.x + handle.width / 2, y: handle.y + handle.height / 2 };
    await page.mouse.move(corner.x, corner.y);
    await page.mouse.down();
    await page.mouse.move(corner.x - 26, corner.y - 40, { steps: 8 });
    await page.mouse.up();
    const resized = (await frame.boundingBox())!;
    const center = { x: resized.x + resized.width / 2, y: resized.y + resized.height / 2 };
    await page.mouse.move(center.x, center.y);
    await page.mouse.down();
    await page.mouse.move(center.x + 7, center.y, { steps: 4 });
    await page.mouse.up();
    await expect(page.getByRole("button", { name: "保存取景" })).toBeEnabled();
    await page.getByRole("button", { name: "保存取景" }).click();
    await expect(page.getByText("手动取景", { exact: true })).toBeVisible();
    const edited = await readAsset(ma);
    const box = edited.stage_frame;
    expect(edited.focus).toEqual(before.focus);

    if (!box) throw new Error("Expected saved stage frame");
    expect(box.width).toBeLessThan(before.image!.portrait_frame!.width);
    expect(box.x).toBeGreaterThan(before.image!.portrait_frame!.x);
    const variant = `stage-${box.x}-${box.y}-${box.width}-${box.height}.webp`;
    await page.screenshot({ path: info.outputPath("editor-standing-manual.png") });
    await page.getByRole("dialog").getByRole("button", { name: "关闭", exact: true }).click();

    // Save the adapted cast and take the real editor → version → lobby route.
    await page.getByRole("button", { name: "模组操作" }).click();
    await page.getByRole("menuitem", { name: "版本与开局…" }).click();

    const [saved] = await Promise.all([
      page.waitForResponse((r) => r.request().method() === "POST" && r.url().endsWith(`/modules/${ws.module.id}/versions`)),
      page.getByRole("button", { name: "保存新版本" }).click(),
    ]);

    expect(saved.ok()).toBe(true);
    const version: { id: string } = await saved.json();
    await page.getByRole("link", { name: "开一局", exact: true }).and(page.locator(`a[href="/play/new/${version.id}"]`)).click();
    await page.waitForURL(/\/play\/new\//);
    await page.getByRole("link", { name: "选择角色", exact: true }).click();
    await expect(page.getByRole("button", { name: "关闭提示" })).toHaveCount(0);
    const selectionUrl = page.url();
    const variants = new Map<string, string>();

    for (const size of [desktop, mobile]) {
      await page.setViewportSize(size);

      for (const [name, label, rendition] of [
        ["马长顺", "standing-manual", variant],
        ["沈平", "shen-standing", shenVariant],
        ["杜知礼", "prop-auto", "/stage-"],
      ]) {
        await page.getByRole("button", { name: `查看 ${name}`, exact: true }).click();
        const art = page.getByTestId("character-portrait");
        await expect.poll(() => art.evaluate((el) => el instanceof HTMLImageElement && el.complete && el.naturalWidth > 0)).toBe(true);
        await expect(page.getByTestId("spotlight-visual")).toHaveCSS("opacity", "1");
        await expect(art).toBeInViewport();
        const src = await art.getAttribute("src");
        expect(src).toContain(rendition);
        variants.set(name, src!);
        await page.screenshot({ path: info.outputPath(`select-${size.width}-${label}.png`) });
      }
    }

    for (const name of variants.keys()) {
      await page.getByRole("button", { name: `查看 ${name}`, exact: true }).click();
      await page.getByRole("radiogroup", { name: `${name}由谁来` }).getByRole("radio", { name: "留给朋友" }).click();
    }

    await page.getByRole("button", { name: "查看 GM", exact: true }).click();
    await page.getByRole("radiogroup", { name: "GM由谁来" }).getByRole("radio", { name: "由我担任" }).click();
    await page.getByRole("button", { name: "开始这一局" }).click();
    await page.waitForURL(/\/play\/gam_/);
    const gameId = new URL(page.url()).pathname.split("/").at(-1)!;
    gameIds.push(gameId);
    const endpoint = `${API}/games/${gameId}`;
    const game: GameDetail = await (await request.get(endpoint)).json();
    const guests = new Map<string, { seat: string; token: string }>();

    for (const seat of game.seats.filter((item) => variants.has(item.name))) {
      const invite: { url: string } = await (await request.post(`${endpoint}/seats/${seat.id}/invites`, { data: {} })).json();
      const claim = await request.post(`${API}/invites/${invite.url.split("/").at(-1)!}/claim`, { data: { display_name: seat.name } });
      expect(claim.ok()).toBe(true);
      const { token }: { token: string } = await claim.json();
      guests.set(seat.name, { seat: seat.id, token });
    }

    const speak = async (name: string, speech: string) => {
      const guest = guests.get(name)!;
      expect((await request.post(`${endpoint}/call`, { data: { seat_ids: [guest.seat] } })).ok()).toBe(true);
      const post = await request.post(`${endpoint}/posts`, { headers: { Authorization: `Bearer ${guest.token}` }, data: { speech } });
      expect(post.ok()).toBe(true);
    };

    expect((await request.post(`${endpoint}/scene`, { data: { title: "春风亭·雪夜", place: "春风亭", members: [...guests.values()].map((g) => g.seat) } })).ok()).toBe(true);
    await readToLatest(page, gameId);
    await page.getByRole("button", { name: "进入沉浸视图" }).click();
    await expect(page.locator("[data-testid='table-backdrop-img']:not([data-leaving])")).toHaveAttribute("src", /\/stage-/);

    for (const [name, speech, label] of [
      ["马长顺", "雪封了路，马还能走。", "standing-manual"],
      ["沈平", "坐下喝盏热茶。", "shen-standing"],
      ["杜知礼", "药箱里还有半包药。", "prop-auto"],
    ]) {
      await speak(name, speech);
      await readToLatest(page, gameId);

      for (const size of [mobile, desktop]) {
        await page.setViewportSize(size);
        const art = page.getByRole("region", { name: "此刻的场景" }).getByRole("img", { name, exact: true });
        await expect(art).toHaveAttribute("src", variants.get(name)!);
        await expect.poll(() => art.evaluate((el) => el instanceof HTMLImageElement && el.complete && el.naturalWidth > 0)).toBe(true);
        await expect(page.locator("[data-testid='table-backdrop-img']:not([data-leaving])")).toHaveCSS("opacity", "1");
        await expect(page.getByRole("region", { name: "此刻的故事" })).toContainText(speech);
        await page.screenshot({ path: info.outputPath(`table-${size.width}-${label}.png`) });
      }
    }

    await openEditor(page, ws.module.id, ma);
    await page.getByRole("button", { name: "恢复自动" }).click();
    await expect(page.getByText("自动取景", { exact: true })).toBeVisible();
    expect((await readAsset(ma)).image).toEqual(before.image);
    await page.screenshot({ path: info.outputPath("editor-standing-restored.png") });
    await page.goto(selectionUrl);
    await page.getByRole("button", { name: "查看 马长顺", exact: true }).click();
    const restored = page.getByTestId("character-portrait");
    await expect(restored).not.toHaveAttribute("src", variants.get("马长顺")!);
    await expect(restored).toHaveAttribute("src", /\/stage-/);
    await expect(page.getByTestId("spotlight-visual")).toHaveCSS("opacity", "1");
    const restoredSrc = await restored.getAttribute("src");
    await page.screenshot({ path: info.outputPath("select-standing-restored.png") });
    await speak("马长顺", "我去备马。");
    await page.goto(`/play/${gameId}`);
    await readToLatest(page, gameId);
    await page.getByRole("button", { name: "进入沉浸视图" }).click();
    await expect(page.getByTestId("immersive-stage-portrait")).toHaveAttribute("src", restoredSrc!);
    await expect(page.locator("[data-testid='table-backdrop-img']:not([data-leaving])")).toHaveCSS("opacity", "1");
    await page.screenshot({ path: info.outputPath("table-standing-restored.png") });
    expect(errors).toEqual([]);
  } finally {
    await request.patch(`${API}/media/${String(ma.avatar_ref)}`, { data: { stage_frame: before.stage_frame } });
    await request.patch(`${API}/media/${String(location.avatar_ref)}`, { data: { stage_frame: place.stage_frame } });

    for (const id of gameIds) await request.delete(`${API}/games/${id}`);
    await request.delete(`${API}/modules/${ws.module.id}`);
  }
});

test("A rule document gains stage framing with its first image on a phone", async ({ page, request }, info) => {
  await sampleVersion(request);
  const rule: RuleSystem = await (await request.get(`${API}/rules/dnd5e_srd`)).json();
  const created = await request.post(`${API}/worlds/${rule.world_id}/entities`, { data: { name: "地形示意图", doc_type: "text" } });
  expect(created.ok()).toBe(true);
  const doc: Entity = await created.json();

  try {
    await page.setViewportSize(mobile);
    await page.goto(`/rules/${rule.system}?doc=${doc.id}`);
    await page.getByRole("button", { name: "设置头像" }).click();
    await expect(page.getByRole("radio", { name: "舞台取景" })).toHaveCount(0);
    await page.locator('input[type=file]').setInputFiles(resolve(import.meta.dirname, "../../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/assets/L01-spring-pavilion-default.png"));
    await page.getByRole("button", { name: "更换头像" }).click();
    await page.getByRole("radio", { name: "舞台取景" }).click();
    const box = page.getByRole("button", { name: "舞台取景框" });
    await expect(box).toBeVisible();
    expect(await box.evaluate((el) => el.style.width === "100%" && el.style.height === "100%")).toBe(true);
    await page.screenshot({ path: info.outputPath("phone-rule-original-and-preview.png") });
    await box.press("Shift+ArrowLeft");
    await page.getByRole("button", { name: "保存取景" }).click();
    await expect(page.getByText("手动取景", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "恢复自动" }).click();
    await expect(page.getByText("自动取景", { exact: true })).toBeVisible();
  } finally {
    await request.delete(`${API}/entities/${doc.id}`);
  }
});
