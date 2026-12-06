import { crc32, deflateSync } from "node:zlib";
import { expect, test } from "@playwright/test";
import { API, watchErrors } from "./helpers";

function makePng(width: number, height: number, rgb: readonly [number, number, number]): Buffer {
  const chunk = (kind: string, data: Buffer) => {
    const body = Buffer.concat([Buffer.from(kind, "latin1"), data]);
    const out = Buffer.alloc(data.length + 12);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(crc32(body), data.length + 8);

    return out;
  };

  const rows = Array.from({ length: height }, () => {
    const row = Buffer.alloc(width * 3 + 1);

    for (let x = 0; x < width; x++) row.set(rgb, x * 3 + 1);

    return row;
  });

  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.set([8, 2, 0, 0, 0], 8);

  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(Buffer.concat(rows))),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

interface ModuleWorkspacePayload {
  module: { id: string; cover_ref: string | null };
  world: { id: string };
  cover: { key: string; width: number; height: number; face: string } | null;
}

interface LibraryPayload {
  modules: { id: string; title: string; cover: { key: string; width: number; height: number; face: string } | null }[];
  samples: { name: string; title: string; module_version_id: string | null; cover: { key: string; width: number; height: number; face: string } | null }[];
}

const createdModuleIds: string[] = [];

test.afterEach(async ({ request }) => {
  while (createdModuleIds.length > 0) {
    const id = createdModuleIds.pop();

    if (id) await request.delete(`${API}/modules/${id}`);
  }
});

test("Module workspace cover authoring projects responsive WebP covers to lobby cards with procedural fallback", async ({ page, request }) => {
  const errors = watchErrors(page, [/^500 GET .*\/api\/v1\/media\/img\//]);
  const title = `雪港灯塔 ${String(Date.now())}`;

  const created: ModuleWorkspacePayload = await (
    await request.post(`${API}/modules`, { data: { title, seed: "灯塔下的雾夜。" } })
  ).json();

  createdModuleIds.push(created.module.id);

  // Start on the workspace frontispiece and set cover #1 via upload.
  await page.goto(`/modules/${created.module.id}`);
  const frontispiece = page.getByRole("region", { name: "工作区扉页" });
  await expect(frontispiece).toBeVisible();
  await frontispiece.getByRole("button", { name: "设置封面" }).click();

  const picker = page.getByRole("dialog", { name: "选择封面" });
  await expect(picker).toBeVisible();
  await picker.locator('input[type="file"]').setInputFiles({
    name: "harbor-cover-one.png",
    mimeType: "image/png",
    buffer: makePng(320, 180, [28, 72, 112]),
  });
  await expect(picker).toBeHidden();

  const coverImg = frontispiece.locator(".ed-cover-art-frame img");
  await expect(coverImg).toBeVisible();
  const firstSrc = await coverImg.getAttribute("src");
  expect(firstSrc).toMatch(/\/api\/v1\/media\/img\/[0-9a-f]{64}\/medium\.webp$/);
  expect(await coverImg.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true);

  const afterFirst: ModuleWorkspacePayload = await (await request.get(`${API}/modules/${created.module.id}`)).json();
  expect(afterFirst.module.cover_ref).toBeTruthy();
  expect(afterFirst.cover).toBeTruthy();

  // Lobby AdventureCard renders the responsive WebP formal cover rather than a procedural placeholder.
  await page.goto("/");
  const card = page.locator(".fs-module-card").filter({ hasText: title }).first();
  await expect(card).toBeVisible();
  const cardCover = card.locator('[data-cover-kind="image"] img');
  await expect(cardCover).toBeVisible();
  await expect(card.locator(".fs-procedural-cover")).toHaveCount(0);
  expect(await cardCover.getAttribute("src")).toBe(firstSrc);
  const srcSet = await cardCover.getAttribute("srcset");
  expect(srcSet).toContain("/thumb.webp 256w");
  expect(srcSet).toContain("/medium.webp 1024w");
  expect(srcSet).toContain("/wide.webp 1600w");
  expect(await cardCover.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true);

  // SampleCard renders a formal cover when a sample provides one, and both AdventureCard and SampleCard
  // gracefully fall back to ProceduralCover if cover image loading fails.
  const injectedCover = afterFirst.cover;

  await page.route("**/api/v1/play/library", async (route) => {
    const response = await route.fetch();
    const payload: LibraryPayload = await response.json();
    const nextSamples = payload.samples.map((sample, index) => (index === 0 ? { ...sample, module_version_id: null, cover: injectedCover } : sample));
    await route.fulfill({ response, json: { ...payload, samples: nextSamples } });
  });

  await page.reload();
  const sampleCard = page.locator(".fs-module-card").filter({ hasText: "示例模组" }).first();
  await expect(sampleCard.locator('[data-cover-kind="image"] img')).toBeVisible();
  expect(await sampleCard.locator('[data-cover-kind="image"] img').evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true);

  await page.route("**/api/v1/media/img/**", (route) => route.fulfill({ status: 500, body: "boom" }));
  await page.reload();
  await expect(page.locator(".fs-module-card").filter({ hasText: title }).first().locator(".fs-procedural-cover")).toBeVisible();
  await expect(page.locator(".fs-module-card").filter({ hasText: "示例模组" }).first().locator(".fs-procedural-cover")).toBeVisible();
  await page.unroute("**/api/v1/media/img/**");
  await page.unroute("**/api/v1/play/library");

  // Replace cover with a second uploaded image, then clear it and confirm procedural fallback returns.
  await page.goto(`/modules/${created.module.id}`);
  await frontispiece.getByRole("button", { name: "更换封面" }).click();
  await expect(picker).toBeVisible();
  await picker.locator('input[type="file"]').setInputFiles({
    name: "harbor-cover-two.png",
    mimeType: "image/png",
    buffer: makePng(320, 180, [132, 46, 38]),
  });
  await expect(picker).toBeHidden();

  await expect(coverImg).not.toHaveAttribute("src", firstSrc ?? "");
  const secondSrc = await coverImg.getAttribute("src");
  expect(secondSrc).toMatch(/\/api\/v1\/media\/img\/[0-9a-f]{64}\/medium\.webp$/);

  await page.goto("/");
  await expect(page.locator(".fs-module-card").filter({ hasText: title }).first().locator('[data-cover-kind="image"] img')).toHaveAttribute("src", secondSrc ?? "");

  await page.goto(`/modules/${created.module.id}`);
  await frontispiece.getByRole("button", { name: "移除封面" }).click();
  await expect(frontispiece.getByRole("button", { name: "设置封面" })).toBeVisible();

  await page.goto("/");
  const clearedCard = page.locator(".fs-module-card").filter({ hasText: title }).first();
  await expect(clearedCard.locator(".fs-procedural-cover")).toBeVisible();
  await expect(clearedCard.locator('[data-cover-kind="image"]')).toHaveCount(0);

  expect(errors).toEqual([]);
});
