import { crc32, deflateSync } from "node:zlib";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { API, openPanel, watchErrors } from "./helpers";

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

interface UploadedMedia {
  id: string;
  key: string;
}

interface ModuleWorkspace {
  module: { id: string };
  world: { id: string };
}

interface EntityResponse {
  id: string;
  body_markdown: string;
  images: Record<string, { key: string; width: number; height: number }>;
}

interface GameDetailOut {
  id: string;
  seats: { id: string; role: string; entity_id: string | null }[];
}

async function uploadImage(request: APIRequestContext, worldId: string, name: string, buffer: Buffer): Promise<UploadedMedia> {
  const response = await request.post(`${API}/worlds/${worldId}/media`, {
    multipart: { file: { name, mimeType: "image/png", buffer } },
  });

  expect(response.ok()).toBe(true);

  return await response.json();
}

test("Body images render in editor, GM book, and character cards and dispatch cleanly to the Story Table", async ({ page, request }) => {
  const errors = watchErrors(page);

  const ws: ModuleWorkspace = await (await request.post(`${API}/modules`, {
    data: { title: "冬夜酒馆配图", seed: "大雪封港。" },
  })).json();

  const badge = await uploadImage(request, ws.world.id, "badge.png", makePng(96, 96, [40, 90, 170]));

  const tavernDoc: { id: string } = await (await request.post(`${API}/worlds/${ws.world.id}/entities`, {
    data: { name: "春满楼", doc_type: "text" },
  })).json();

  const importedMara: { created: string[] } = await (await request.post(`${API}/worlds/${ws.world.id}/entries/markdown`, {
    data: {
      files: [{
        filename: "林青.md",
        text: `---\nname: 林青\ntype: character\nmeta:\n  seat: player\n---\n\n巡港守卫。\n\n![银质徽章](asset:${badge.id})\n`,
      }],
      actions: { "林青.md": "create" },
    },
  })).json();

  const maraId = importedMara.created[0];
  let gameId: string | null = null;

  try {
    // 1. Workshop editor: insert standalone body image via toolbar picker, edit inline alt, verify persistence.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(`/modules/${ws.module.id}?doc=${tavernDoc.id}`);

    const editor = page.locator("[data-document-editor]");
    await expect(editor).toBeVisible();
    await editor.click();
    await page.keyboard.type("炉火正旺。");

    await page.getByRole("button", { name: "插入图片" }).click();
    const dialog = page.getByRole("dialog", { name: "插入图片" });
    await expect(dialog).toBeVisible();
    await dialog.locator('input[type="file"]').setInputFiles({
      name: "snow-tavern.png",
      mimeType: "image/png",
      buffer: makePng(128, 96, [180, 195, 220]),
    });
    await expect(dialog).toBeHidden();

    const figure = page.locator("figure[data-testid='document-image']");
    await expect(figure).toBeVisible();
    const figureImg = figure.locator("img");
    await expect(figureImg).toHaveAttribute("loading", "lazy");
    await expect(figureImg).toHaveAttribute("srcset", /thumb\.webp 256w.*medium\.webp 1024w/);
    await expect(figureImg).toHaveAttribute("width", "128");
    await expect(figureImg).toHaveAttribute("height", "96");

    const altInput = figure.getByRole("textbox", { name: "图片说明" });
    await altInput.fill("雪夜酒馆");
    await expect(page.getByTestId("editor-saved")).toHaveText("已保存");

    await expect.poll(async () => {
      const entity: EntityResponse = await (await request.get(`${API}/entities/${tavernDoc.id}`)).json();

      return entity.body_markdown;
    }).toContain("![雪夜酒馆](asset:med_");

    const savedTavern: EntityResponse = await (await request.get(`${API}/entities/${tavernDoc.id}`)).json();
    const insertedAssetId = Object.keys(savedTavern.images)[0];
    const insertedKey = savedTavern.images[insertedAssetId].key;

    // Reload workshop page and verify lossless sourceBlock figure round-trip.
    await page.reload();
    await expect(page.locator("figure[data-testid='document-image'] img")).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${insertedKey}/medium\\.webp$`));
    await expect(page.locator("figure[data-testid='document-image']").getByRole("textbox", { name: "图片说明" })).toHaveValue("雪夜酒馆");

    // 2. Freeze module version and open a human-GM game.
    const version: { id: string } = await (await request.post(`${API}/modules/${ws.module.id}/versions`, { data: {} })).json();

    const detail: GameDetailOut = await (await request.post(`${API}/module-versions/${version.id}/games`, {
      data: {
        seats: [
          { occupant: "me", role: "gm" },
          { entity_id: maraId, occupant: "ai" },
        ],
      },
    })).json();

    gameId = detail.id;
    await page.goto(`/play/${gameId}`);

    // Character card modal in GM desk renders Mara's embedded body image via MarkdownText.
    await openPanel(page, "GM");
    await page.getByRole("button", { name: "林青的操作" }).click();
    await page.getByRole("menuitem", { name: "查看人物文档和线索" }).click();
    const seatDialog = page.getByRole("dialog", { name: "林青" });
    const cardBodyImg = seatDialog.locator("figure[data-testid='reading-image'] img").first();
    await expect(cardBodyImg).toBeVisible();
    await expect(cardBodyImg).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${badge.key}/medium\\.webp$`));
    await expect(cardBodyImg).toHaveAttribute("loading", "lazy");
    await seatDialog.getByRole("button", { name: "关闭" }).click();

    // GM Book renders the tavern's standalone body image.
    await openPanel(page, "模组");
    await page.locator("[data-testid='book-entry'] summary", { hasText: "春满楼" }).click();
    await expect(page.locator("[data-testid='book-entry'] figure[data-testid='document-image'] img")).toHaveAttribute(
      "src",
      new RegExp(`/api/v1/media/img/${insertedKey}/medium\\.webp$`),
    );

    // Human GM dispatches the tavern's body image to the scene background and to the story stream.
    await openPanel(page, "GM");
    await page.getByRole("button", { name: /^切换场景/ }).click();
    await page.getByRole("combobox", { name: "场景地点" }).click();
    await page.getByRole("option", { name: /^春满楼/ }).click();
    await page.getByRole("combobox", { name: "场景配图（可选）" }).click();
    await page.getByRole("option", { name: /雪夜酒馆/ }).click();
    await page.getByRole("button", { name: "更新场景" }).click();

    // Reading mode stays unobstructed without a scene backdrop; immersive view shows the selected body image.
    await expect(page.getByTestId("table-backdrop")).toHaveCount(0);
    await page.getByRole("button", { name: "进入沉浸视图" }).click();
    const backdrop = page.getByTestId("table-backdrop-img");
    await expect(backdrop).toBeVisible();
    await expect(backdrop).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${insertedKey}/medium\\.webp$`));
    await page.getByRole("button", { name: "返回事件流" }).click();
    await expect(page.getByTestId("table-backdrop")).toHaveCount(0);

    await page.getByRole("button", { name: "展示资料图" }).click();
    const showDialog = page.getByRole("dialog", { name: "展示资料图" });
    await showDialog.getByRole("combobox", { name: "来源文档" }).click();
    await page.getByRole("option", { name: /^春满楼/ }).click();
    await showDialog.getByLabel("配文（可选）").fill("推开木门，风雪扑面而来。");
    await showDialog.getByRole("button", { name: "展示给当前场景" }).click();
    await expect(showDialog).toBeHidden();

    const storyAttachment = page.getByTestId("narration-illustrated").filter({ hasText: "推开木门，风雪扑面而来。" }).locator("[data-testid='story-attachment'] img");
    await expect(storyAttachment).toBeVisible();
    await expect(storyAttachment).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${insertedKey}/medium\\.webp$`));
    await expect(storyAttachment).toHaveAttribute("loading", "lazy");

    expect(errors).toEqual([]);
  } finally {
    if (gameId) await request.delete(`${API}/games/${gameId}`);
    await request.delete(`${API}/modules/${ws.module.id}`);
  }
});
