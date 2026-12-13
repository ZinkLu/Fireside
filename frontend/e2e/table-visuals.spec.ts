import { crc32, deflateSync } from "node:zlib";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { API, collectRollStage, openPanel, watchErrors } from "./helpers";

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
  image: { key: string; width: number; height: number; face: string };
}

interface ModuleWorkspace {
  module: { id: string };
  world: { id: string };
}

interface GameDetailOut {
  id: string;
  seats: { id: string; role: string; entity_id: string | null }[];
}

async function uploadImage(request: APIRequestContext, worldId: string, name: string, buffer: Buffer): Promise<UploadedMedia> {
  const response = await request.post(`${API}/worlds/${worldId}/media`, {
    multipart: {
      file: { name, mimeType: "image/png", buffer },
    },
  });

  expect(response.ok()).toBe(true);

  return await response.json();
}

test("Story Table renders scene backdrop, speaker faces, standing portrait, roll avatar, clue attachment, and mobile banner", async ({ page, request }) => {
  const errors = watchErrors(page);

  const ws: ModuleWorkspace = await (await request.post(`${API}/modules`, {
    data: { title: "雪夜画卷", seed: "风雪拍窗。" },
  })).json();

  const portrait = await uploadImage(request, ws.world.id, "mara.png", makePng(64, 80, [180, 60, 50]));
  const npcPortrait = await uploadImage(request, ws.world.id, "keeper.png", makePng(64, 80, [50, 140, 180]));
  const sceneArt = await uploadImage(request, ws.world.id, "hall.png", makePng(120, 80, [70, 90, 60]));
  const clueArt = await uploadImage(request, ws.world.id, "letter.png", makePng(80, 60, [160, 130, 70]));

  const mara: { id: string } = await (await request.post(`${API}/worlds/${ws.world.id}/entities`, {
    data: { name: "林青", doc_type: "character", avatar_ref: portrait.id, meta: { seat: "player" } },
  })).json();

  const quinn: { id: string } = await (await request.post(`${API}/worlds/${ws.world.id}/entities`, {
    data: { name: "周白", doc_type: "character", meta: { seat: "player" } },
  })).json();

  await request.post(`${API}/worlds/${ws.world.id}/entities`, {
    data: { name: "掌柜", doc_type: "character", avatar_ref: npcPortrait.id },
  });

  const hall: { id: string } = await (await request.post(`${API}/worlds/${ws.world.id}/entities`, {
    data: { name: "春满楼大堂", doc_type: "text", avatar_ref: sceneArt.id },
  })).json();

  const letter: { id: string } = await (await request.post(`${API}/worlds/${ws.world.id}/entities`, {
    data: { name: "火漆密信", doc_type: "text", avatar_ref: clueArt.id },
  })).json();

  const version: { id: string } = await (await request.post(`${API}/modules/${ws.module.id}/versions`, { data: {} })).json();

  const detail: GameDetailOut = await (await request.post(`${API}/module-versions/${version.id}/games`, {
    data: {
      seats: [
        { occupant: "me", role: "gm" },
        { entity_id: mara.id, occupant: "ai" },
        { entity_id: quinn.id, occupant: "ai" },
      ],
    },
  })).json();

  const gameId = detail.id;
  const maraSeat = detail.seats.find((s) => s.entity_id === mara.id);

  if (!maraSeat) throw new Error("Expected Mara seat");

  try {
    expect((await request.post(`${API}/games/${gameId}/scene`, {
      data: { title: "春满楼大堂", time: "子时", place: hall.id },
    })).ok()).toBe(true);

    // Consecutive speech + action from an unseated illustrated NPC: only the first line gets a speaker face.
    expect((await request.post(`${API}/games/${gameId}/npc-lines`, {
      data: { name: "掌柜", speech: "客官请进。", action: "提灯引路" },
    })).ok()).toBe(true);

    expect((await request.post(`${API}/games/${gameId}/gm-rolls`, {
      data: { actor: "林青", formula: "1d20", reason: "听声辨位", target: 10 },
    })).ok()).toBe(true);

    expect((await request.post(`${API}/games/${gameId}/reveals`, {
      data: { seats: [maraSeat.id], title: "密信", text: "蜡印已被动过。", doc: letter.id },
    })).ok()).toBe(true);

    // A clue with no recipients is laid on the table for everyone in the scene.
    expect((await request.post(`${API}/games/${gameId}/reveals`, {
      data: { seats: [], title: "告示", text: "城门今夜不闭。" },
    })).ok()).toBe(true);

    // Desktop (>1360px): reading mode stays clean (no backdrop/standing portrait); CastList, RollCard, clues render avatars.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(`/play/${gameId}`);

    await expect(page.getByTestId("table-backdrop")).toHaveCount(0);
    await expect(page.getByTestId("table-portrait")).toHaveCount(0);

    const castImg = page.getByTestId("cast-row").filter({ hasText: "林青" }).locator("[data-testid='avatar'] > img");
    await expect(castImg).toBeVisible();
    await expect(castImg).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${portrait.key}/${portrait.image.face}\\.webp$`));

    // Character without an image falls back cleanly to initial-letter avatar.
    const fallbackRow = page.getByTestId("cast-row").filter({ hasText: "周白" });
    await expect(fallbackRow.getByTestId("avatar-char")).toHaveText("周");
    await expect(fallbackRow.locator("[data-testid='avatar'] > img")).toHaveCount(0);

    // Consecutive run: speech line shows 28px speaker face, immediate continuation action does not repeat it.
    const npcSpeech = page.locator("[data-kind='speech']").filter({ hasText: "客官请进。" });
    const npcAction = page.locator("[data-kind='action']").filter({ hasText: "提灯引路" });
    await expect(npcSpeech.locator("[data-testid='speaker-cue'] [role='img'] > img")).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${npcPortrait.key}/${npcPortrait.image.face}\\.webp$`));
    await expect(npcAction.getByTestId("speaker-cue")).toHaveCount(0);

    // The GM opens with an unread roll: collapse its dice stage into the feed card first.
    await collectRollStage(page);

    // RollCard renders 48px face avatar.
    const rollImg = page.getByTestId("roll-result").filter({ hasText: "听声辨位" }).locator("[role='img'] > img");
    await expect(rollImg).toBeVisible();
    await expect(rollImg).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${portrait.key}/${portrait.image.face}\\.webp$`));

    // The public clue joins the story as a clue cue.
    await expect(page.getByTestId("clue-cue").filter({ hasText: "告示" })).toContainText("城门今夜不闭。");

    // GM private whisper panel displays the clue attachment lazily via medium rendition.
    await openPanel(page, "私信");
    const clueImg = page.locator("[data-testid='clue-attachment'] > img");
    await expect(clueImg).toBeVisible();
    await expect(clueImg).toHaveAttribute("loading", "lazy");
    await expect(clueImg).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${clueArt.key}/medium\\.webp$`));

    // Immersive view shows the scene backdrop and active speaker stage portrait.
    await page.getByRole("button", { name: "进入沉浸视图" }).click();
    const backdrop = page.getByTestId("table-backdrop-img");
    await expect(backdrop).toBeVisible();
    await expect(backdrop).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${sceneArt.key}/medium\\.webp$`));
    const stagePortrait = page.getByTestId("immersive-stage-portrait");
    await expect(stagePortrait).toBeVisible();
    await expect(stagePortrait).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${portrait.key}/medium\\.webp$`));

    // Mobile (390px) in immersive view: shares the scene backdrop and does not mount reading standing portrait.
    await page.setViewportSize({ width: 390, height: 844 });
    const mobileBackdrop = page.locator("[data-testid='story-surface'][data-layout='phone'] [data-testid='table-backdrop-img']:not([data-leaving])");
    await expect(mobileBackdrop).toBeVisible();
    await expect(mobileBackdrop).toHaveAttribute("src", new RegExp(`/api/v1/media/img/${sceneArt.key}/medium\\.webp$`));
    await expect(page.getByTestId("table-portrait")).toHaveCount(0);

    // Clearing scene place falls back cleanly with no empty placeholders.
    expect((await request.post(`${API}/games/${gameId}/scene`, { data: { place: null } })).ok()).toBe(true);
    await expect(page.locator("[data-testid='story-surface'][data-layout='phone'] [data-testid='table-backdrop']")).toHaveCount(0);

    expect(errors).toEqual([]);
  } finally {
    await request.delete(`${API}/games/${gameId}`);
    await request.delete(`${API}/modules/${ws.module.id}`);
  }
});
