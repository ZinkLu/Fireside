import type { Entity, MediaAsset, ModuleFrontPage, ModuleVersion, ModuleWorkspace, StageFrame } from "@fireside/api-client";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";
import { API, watchErrors } from "./helpers";

const title = "雾渡来信";
const lead = "渡口停航的第三天，一封湿透的信从对岸漂来。落款是你们失踪多年的朋友。";
const heading = "最后一班渡船";
const invitation = "天黑前，去山口的旧亭等船。带上信，也带上一件愿意留在对岸的东西。";
const secret = "Only the GM knows who sealed the letter.";
const hero = resolve("../assets/hero.webp");
const illustration = resolve("../backend/packages/fireside-samples/src/fireside_samples/play/spring-pavilion/assets/L05-old-wooden-pavilion-default.png");

async function loaded(image: Locator) {
  await image.evaluate(async el => {
    if (!(el instanceof HTMLImageElement)) throw new Error("Expected an image");
    await el.decode();
    await new Promise<void>(done => requestAnimationFrame(() => requestAnimationFrame(() => { done(); })));
  });
}

async function publish(page: Page, moduleId: string): Promise<ModuleVersion> {
  await page.getByRole("button", { name: "模组操作" }).click();
  await page.getByRole("menuitem", { name: "版本与开局…" }).click();

  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === "POST" && r.url().endsWith(`/modules/${moduleId}/versions`)),
    page.getByRole("button", { name: "保存新版本" }).click(),
  ]);

  expect(response.ok()).toBe(true);

  return response.json();
}

async function frameCover(page: Page, orientation: "wide" | "vertical", evidence: string): Promise<StageFrame> {
  await page.getByRole("button", { name: "更换封面" }).click();
  const dialog = page.getByRole("dialog", { name: "选择封面" });
  await dialog.getByRole("radio", { name: "头像取景" }).click();
  const avatar = await dialog.getByRole("button", { name: "头像取景框" }).boundingBox();
  expect(Math.abs(avatar!.width - avatar!.height)).toBeLessThan(1);
  await dialog.getByRole("radio", { name: "舞台取景" }).click();
  const frame = dialog.getByRole("button", { name: "舞台取景框" });

  for (let i = 0; i < (orientation === "wide" ? 12 : 47); i++) await frame.press("Shift+ArrowLeft");

  for (let i = 0; i < 4; i++) await frame.press(orientation === "wide" ? "Shift+ArrowUp" : "Shift+ArrowDown");

  for (let i = 0; i < (orientation === "wide" ? 6 : 21); i++) await frame.press("ArrowRight");

  const [saved] = await Promise.all([
    page.waitForResponse(r => r.request().method() === "PATCH" && r.url().includes("/media/")),
    dialog.getByRole("button", { name: "保存取景" }).click(),
  ]);

  expect(saved.ok()).toBe(true);
  const asset: MediaAsset = await saved.json();
  const box = asset.stage_frame;

  if (!box) throw new Error("Stage frame was not saved");
  expect(box.width > box.height).toBe(orientation === "wide");
  await expect(dialog.getByText("手动取景", { exact: true })).toBeVisible();
  await page.screenshot({ animations: "disabled", path: evidence });
  await dialog.getByRole("button", { name: "关闭", exact: true }).click();

  return box;
}

test("An author publishes one illustrated title page, and readers can open, skip, or play it on desktop and mobile", async ({ browser, page, request }, info) => {
  test.setTimeout(150_000);
  await page.emulateMedia({ reducedMotion: "reduce" });
  const errors = watchErrors(page);
  const response = await request.post(`${API}/modules`, { data: { title, seed: secret } });
  expect(response.ok()).toBe(true);
  const ws: ModuleWorkspace = await response.json();
  const id = ws.module.id;
  const modules = [id];
  const games: string[] = [];

  const phone = await browser.newContext({
    baseURL: new URL(response.url()).origin, viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, reducedMotion: "reduce", isMobile: true, hasTouch: true,
  });

  try {
    const seat = await request.post(`${API}/worlds/${ws.world.id}/entities`, {
      data: { name: "摆渡人", doc_type: "character", summary: "记得山路，也认得对岸的灯。", meta: { seat: "player" } },
    });

    expect(seat.ok()).toBe(true);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(`/modules/${id}`);
    const editor = page.locator("[data-document-editor][contenteditable=true]");
    await editor.click();
    await page.keyboard.insertText(lead);
    await page.keyboard.press("Enter");
    await page.keyboard.press("Control+Alt+2");
    await page.keyboard.insertText(heading);
    await page.keyboard.press("Enter");
    await page.keyboard.insertText(invitation);
    await page.keyboard.press("Enter");
    await page.getByRole("button", { name: "插入图片" }).click();
    const insert = page.getByRole("dialog", { name: "插入图片" });
    await insert.locator("input[type=file]").setInputFiles(illustration);
    await expect(insert).toBeHidden();
    const caption = editor.getByRole("textbox", { name: "图片说明" });
    await caption.click();
    await expect(caption).toBeFocused();
    await caption.fill("通往渡口的山亭");
    await expect(caption).toHaveValue("通往渡口的山亭");
    await expect.poll(async () => {
      const doc: Entity = await (await request.get(`${API}/entities/${ws.module.front_page_id}`)).json();

      return doc.body_markdown;
    }).toContain("![通往渡口的山亭](asset:");
    await loaded(editor.locator("figure img"));
    await page.screenshot({ animations: "disabled", path: info.outputPath("workshop-body.png") });
    await page.getByRole("button", { name: "预览发布效果" }).click();
    const preview = page.getByRole("dialog", { name: "发布预览" });
    await expect(preview.getByTestId("procedural-cover")).toBeVisible();
    await preview.getByRole("button", { name: "关闭", exact: true }).click();
    await page.getByRole("button", { name: "设置封面" }).click();
    const picker = page.getByRole("dialog", { name: "选择封面" });
    await picker.locator("input[type=file]").setInputFiles(hero);
    await expect(picker).toBeHidden();

    const versions: ModuleVersion[] = [];

    for (const orientation of ["wide", "vertical"] as const) {
      if (versions.length) await page.goto(`/modules/${id}?doc=${ws.module.front_page_id}`);
      const box = await frameCover(page, orientation, info.outputPath(`workshop-${orientation}-frame.png`));
      await page.getByRole("button", { name: "预览发布效果" }).click();
      const variant = `stage-${box.x}-${box.y}-${box.width}-${box.height}.webp`;
      const previewCover = preview.getByRole("img", { name: `${title} 封面` });
      await expect(previewCover).toHaveAttribute("src", new RegExp(variant));
      await loaded(previewCover);
      await expect(preview.getByRole("heading", { name: heading })).toBeVisible();
      await page.screenshot({ animations: "disabled", path: info.outputPath(`workshop-${orientation}-page.png`) });
      await preview.getByRole("radio", { name: "大厅卡片" }).click();
      await expect(preview.getByTestId("module-card")).toContainText(lead);
      await expect(preview.getByTestId("module-card")).not.toContainText(invitation);
      await expect(preview.locator("[data-testid='module-card'] img")).toHaveAttribute("src", new RegExp(variant));
      await page.screenshot({ animations: "disabled", path: info.outputPath(`workshop-${orientation}-card.png`) });
      await preview.getByRole("button", { name: "关闭", exact: true }).click();

      const version = await publish(page, id);
      versions.push(version);
      const reader = orientation === "wide" ? page : await phone.newPage();
      const readerErrors = reader === page ? errors : watchErrors(reader);
      await reader.goto("/");
      const card = reader.getByTestId("module-card").filter({ hasText: title }).first();
      await expect(card).toContainText(lead);
      await expect(card.locator("img")).toHaveAttribute("src", new RegExp(variant));
      await loaded(card.locator("img"));
      await card.scrollIntoViewIfNeeded();
      await reader.screenshot({ animations: "disabled", path: info.outputPath(`lobby-${orientation}-card.png`) });
      await card.getByRole("link", { name: "开一局" }).click();
      const article = reader.getByRole("article", { name: "玩家扉页" });
      await expect(article.getByRole("heading", { name: title })).toBeVisible();
      await expect(article.getByRole("heading", { name: heading })).toBeVisible();
      const cover = article.getByRole("img", { name: `${title} 封面` });
      await expect(cover).toHaveAttribute("src", new RegExp(variant));
      await loaded(cover);
      await reader.screenshot({ animations: "disabled", path: info.outputPath(`opening-${orientation}.png`) });
      const inline = article.getByRole("img", { name: "通往渡口的山亭" });
      await inline.scrollIntoViewIfNeeded();
      await loaded(inline);
      await expect(article).toContainText(invitation);
      expect(await reader.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      await reader.screenshot({ animations: "disabled", path: info.outputPath(`opening-${orientation}-body.png`) });
      const other = await (orientation === "wide" ? phone : page.context()).newPage();
      await other.emulateMedia({ reducedMotion: "reduce" });
      await other.goto(`/play/new/${version.id}`);
      const otherCover = other.getByRole("img", { name: `${title} 封面` });
      await loaded(otherCover);
      await expect(otherCover).toHaveAttribute("src", new RegExp(variant));
      const art = (await otherCover.boundingBox())!;
      const copy = (await other.getByRole("heading", { name: title, exact: true }).boundingBox())!;

      if (orientation === "vertical") expect(copy.x).toBeGreaterThanOrEqual(art.x + art.width);
      else expect(copy.y).toBeGreaterThanOrEqual(art.y + art.height);
      await other.screenshot({ animations: "disabled", path: info.outputPath(`opening-${orientation}-${orientation === "wide" ? "phone" : "desktop"}.png`) });
      await other.close();
      await article.getByRole("link", { name: "选择角色" }).click();
      await reader.getByRole("button", { name: "查看 摆渡人" }).click();
      await reader.getByRole("radio", { name: "由我扮演" }).click();
      await reader.getByRole("link", { name: "模组扉页" }).click();
      await reader.getByRole("link", { name: "直接选角" }).click();
      await expect(reader.getByRole("radio", { name: "由我扮演" })).toBeChecked();
      await reader.screenshot({ animations: "disabled", path: info.outputPath(`seats-${orientation}.png`) });
      await reader.getByRole("button", { name: "开始这一局" }).click();
      await reader.waitForURL(/\/play\/gam_/);
      games.push(new URL(reader.url()).pathname.split("/").at(-1)!);
      await expect(reader.locator("[data-testid='narration'] p").first()).toHaveText(/\S+/);
      await reader.screenshot({ animations: "disabled", path: info.outputPath(`table-${orientation}.png`) });
      expect(readerErrors).toEqual([]);
    }

    // Fetch the first release again after reframing, then install its actual archive.
    const original: ModuleFrontPage = await (await request.get(`${API}/module-versions/${versions[0].id}/lobby`)).json();
    expect(JSON.stringify(original)).not.toContain(secret);
    const archive = await request.get(`${API}/module-versions/${versions[0].id}/package`);

    const installed = await request.post(`${API}/modules/import`, {
      multipart: { file: { name: "Fog-Ferry.zip", mimeType: "application/zip", buffer: await archive.body() } },
    });

    expect(installed.ok()).toBe(true);
    const copy: ModuleWorkspace = await installed.json();
    modules.push(copy.module.id);
    await page.goto(`/play/new/${copy.latest_version!.id}`);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    const originalBox = original.cover!.stage_frame!;
    await expect(page.getByRole("img", { name: `${title} 封面` })).toHaveAttribute("src",
      new RegExp(`stage-${originalBox.x}-${originalBox.y}-${originalBox.width}-${originalBox.height}`));
    await loaded(page.getByRole("img", { name: "通往渡口的山亭" }));
    await page.getByRole("link", { name: "直接选角" }).click();
    await expect(page.getByRole("button", { name: "查看 摆渡人" })).toBeVisible();
    expect(errors).toEqual([]);
  } finally {
    await phone.close();

    for (const game of games) await request.delete(`${API}/games/${game}`);

    for (const moduleId of modules) await request.delete(`${API}/modules/${moduleId}`);
  }
});

test("A pre-title-page package opens its historical invitation and keeps the GM book out of the reader", async ({ page, request }, info) => {
  const oldText = "钟楼熄灯以后，码头的渡船仍会等一个人。";
  const privateNote = "The bell keeper cut the mooring line.";

  const files = {
    "module.md": `---\ntitle: 钟楼渡口\n---\n\n${oldText}`,
    "Title Page.md": `# GM notebook\n\n${privateNote}`,
    "Lookout.md": "---\nname: 瞭望员\ntype: character\nmeta: {seat: player}\n---\nA private debt.",
  };

  const archive = execFileSync(resolve("../backend/.venv/bin/python"), ["-c", [
    "import io, json, sys, zipfile",
    "data = io.BytesIO()",
    "with zipfile.ZipFile(data, 'w') as archive:",
    "    for path, body in json.load(sys.stdin).items():",
    "        archive.writestr(path, body)",
    "sys.stdout.buffer.write(data.getvalue())",
  ].join("\n")], { input: JSON.stringify(files) });

  const install = await request.post(`${API}/modules/import`, {
    multipart: { file: { name: "Old-Bell.zip", mimeType: "application/zip", buffer: archive } },
  });

  expect(install.ok()).toBe(true);
  const ws: ModuleWorkspace = await install.json();
  const version = ws.latest_version!;

  try {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    const card = page.getByTestId("module-card").filter({ hasText: "钟楼渡口" });
    await expect(card).toContainText(oldText);
    await expect(card.getByTestId("procedural-cover")).toBeVisible();
    await card.getByRole("link", { name: "直接选角" }).click();
    await expect(page.getByRole("button", { name: "查看 瞭望员" })).toBeVisible();
    await page.getByRole("link", { name: "模组扉页" }).click();
    const article = page.getByRole("article", { name: "玩家扉页" });
    await expect(article).toContainText(oldText);
    const lobby = await request.get(`${API}/module-versions/${version.id}/lobby`);
    expect(await lobby.text()).not.toContain(privateNote);
    await page.screenshot({ animations: "disabled", path: info.outputPath("legacy-opening.png") });
  } finally {
    await request.delete(`${API}/modules/${ws.module.id}`);
  }
});
