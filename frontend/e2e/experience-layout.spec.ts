import { expect, test } from "@playwright/test";
import { API, closePanel, collectRollStage, openGame, openPanel, sampleVersion } from "./helpers";

const viewports = [
  { width: 1440, height: 900 },
  { width: 1100, height: 900 },
  { width: 390, height: 844 },
];

for (const viewport of viewports) {
  test(`Table materials and compact rolls fit ${viewport.width}px with reduced motion`, async ({ page, request }, testInfo) => {
    await page.setViewportSize(viewport);
    const versionId = await sampleVersion(request);
    const eventsLoaded = page.waitForResponse((res) => res.url().includes("/events") && res.status() === 200);
    const url = await openGame(page, versionId, { GM: "me" });
    const gameId = url.split("/").at(-1)!;
    await eventsLoaded;
    await expect(page.getByRole("textbox", { name: "GM 说" })).toBeVisible();

    const roll = async (index: number) => {
      const response = await request.post(`${API}/games/${gameId}/gm-rolls`, { data: {
        actor: "守灯人", formula: "1d20", reason: `三宽度检定 ${String(index)}`, target: 13, secret: false, client_key: `layout-${String(viewport.width)}-${String(index)}`,
      } });

      expect(response.ok()).toBe(true);
    };

    await roll(1);
    await collectRollStage(page);
    const cards = page.getByTestId("roll-result");
    await expect(cards.filter({ hasText: "三宽度检定 1" })).toBeVisible();

    const sheetButton = page.getByRole("button", { name: /^座位/ }).first();

    if (await sheetButton.isVisible()) await sheetButton.click();
    else await openPanel(page, "座位");
    const name = page.getByRole("list", { name: "座位列表", exact: true }).getByTestId("seat-card").filter({ hasText: "马长顺" }).locator("[data-testid='seat-card-name'] strong");
    await expect(name).toBeVisible();
    await expect(name).toHaveCSS("white-space", "nowrap");
    expect((await name.boundingBox())?.height).toBeLessThanOrEqual(24);
    await closePanel(page);

    const firstCard = cards.filter({ hasText: "三宽度检定 1" });
    const bounds = await firstCard.boundingBox();
    expect(bounds?.x).toBeGreaterThanOrEqual(0);
    expect((bounds?.x ?? 0) + (bounds?.width ?? 0)).toBeLessThanOrEqual(viewport.width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await expect(page.locator("[data-testid='table-layout'] [data-variant='primary']")).toHaveCount(1);

    await page.emulateMedia({ reducedMotion: "reduce" });
    await roll(2);
    const reducedCard = cards.filter({ hasText: "三宽度检定 2" });
    await expect(reducedCard).toHaveAttribute("data-settled", "true");
    const canvas = reducedCard.locator("canvas").first();
    expect((await canvas.boundingBox())?.width).toBe(50);
    await expect(reducedCard).toHaveCSS("animation-duration", "0s");
    await page.screenshot({ path: testInfo.outputPath(`table-${String(viewport.width)}.png`), fullPage: true });
  });
}

interface ImagePayload {
  key: string;
  width: number;
  height: number;
  face: string;
}

interface LobbySeatPayload {
  role: string;
  avatar: ImagePayload | null;
}

interface LobbyPayload {
  seats: LobbySeatPayload[];
}

interface BoxMetrics {
  cx: number;
  cy: number;
  width: number;
  height: number;
}

function makePortraitSvg(width: number, height: number, fill: string): string {
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${String(width)}" height="${String(height)}" viewBox="0 0 ${String(width)} ${String(height)}">`,
    `<rect width="${String(width)}" height="${String(height)}" fill="${fill}" />`,
    `<circle cx="${String(width / 2)}" cy="${String(height / 2)}" r="${String(Math.min(width, height) * 0.25)}" fill="#ffd27d" />`,
    "</svg>",
  ].join("");
}

function expectCentered(a: BoxMetrics, b: BoxMetrics, label: string) {
  expect(Math.abs(a.cx - b.cx), `${label} horizontal offset`).toBeLessThanOrEqual(1);
  expect(Math.abs(a.cy - b.cy), `${label} vertical offset`).toBeLessThanOrEqual(1);
}

test("Character select aligns avatars and frames across crest variants, portrait ratios and viewports", async ({ page, request }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const versionId = await sampleVersion(request);
  const lobbyUrl = `**/api/v1/module-versions/${versionId}/lobby`;

  // Exercise the no-art crests explicitly; the bundled cast has portrait artwork.
  await page.route(lobbyUrl, async (route) => {
    const response = await route.fetch();
    const payload: LobbyPayload = await response.json();

    for (const seat of payload.seats) seat.avatar = null;

    await route.fulfill({ response, json: payload });
  });
  await page.goto(`/play/new/${versionId}#seats`);
  await expect(page.getByRole("button", { name: "开始这一局" })).toBeVisible();

  const crestCases = [
    { name: "GM", variant: "compass" },
    { name: "马长顺", variant: "ring" },
    { name: "方小满", variant: "diamond" },
  ] as const;

  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 1280, height: 800 },
    { width: 900, height: 800 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);

    for (const entry of crestCases) {
      await page.getByRole("button", { name: `查看 ${entry.name}`, exact: true }).click();
      await expect(page.locator(`[data-testid='spotlight-orbit'][data-variant='${entry.variant}']`)).toBeVisible();

      const metrics = await page.evaluate(() => {
        const box = (element: Element | null): BoxMetrics | null => {
          if (!element) return null;
          const rect = element.getBoundingClientRect();

          return { cx: rect.x + rect.width / 2, cy: rect.y + rect.height / 2, width: rect.width, height: rect.height };
        };

        const svg = document.querySelector("[data-testid='spotlight-orbit-svg']");
        let svgGraphics: BoxMetrics | null = null;

        if (svg) {
          let minX = Infinity;
          let minY = Infinity;
          let maxX = -Infinity;
          let maxY = -Infinity;

          for (const child of svg.children) {
            const rect = child.getBoundingClientRect();
            minX = Math.min(minX, rect.left);
            minY = Math.min(minY, rect.top);
            maxX = Math.max(maxX, rect.right);
            maxY = Math.max(maxY, rect.bottom);
          }

          svgGraphics = { cx: (minX + maxX) / 2, cy: (minY + maxY) / 2, width: maxX - minX, height: maxY - minY };
        }

        const pips = [...document.querySelectorAll("[data-testid='launch-bar-pip']")].map((pip) => ({
          ring: box(pip.querySelector("[data-testid='launch-bar-pip-ring']")),
          avatar: box(pip.querySelector("[data-testid='avatar']")),
        }));

        return {
          overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          medallion: box(document.querySelector("[data-testid='spotlight-medallion']")),
          medallionRing: box(document.querySelector("[data-testid='spotlight-medallion-ring']")),
          orbit: box(document.querySelector("[data-testid='spotlight-orbit']")),
          orbitFrame: box(document.querySelector("[data-testid='spotlight-orbit-frame']")),
          orbitSvg: box(svg),
          svgGraphics,
          watermark: box(document.querySelector("[data-testid='spotlight-watermark']")),
          pips,
        };
      });

      const prefix = `${String(viewport.width)}px ${entry.name} (${entry.variant})`;
      expect(metrics.overflow, `${prefix} overflow`).toBeLessThanOrEqual(1);
      expect(metrics.medallion).not.toBeNull();
      expect(metrics.medallionRing).not.toBeNull();
      expect(metrics.orbit).not.toBeNull();
      expect(metrics.watermark).not.toBeNull();

      if (metrics.medallion && metrics.medallionRing && metrics.orbit && metrics.watermark) {
        expectCentered(metrics.medallion, metrics.orbit, `${prefix} medallion vs orbit`);
        expectCentered(metrics.medallion, metrics.medallionRing, `${prefix} medallion vs ring`);
        expectCentered(metrics.medallion, metrics.watermark, `${prefix} medallion vs watermark`);

        if (metrics.orbitFrame) {
          expectCentered(metrics.medallion, metrics.orbitFrame, `${prefix} medallion vs diamond frame`);
        }

        if (metrics.orbitSvg && metrics.svgGraphics) {
          expect(Math.abs(metrics.orbitSvg.width - metrics.orbitSvg.height), `${prefix} svg square`).toBeLessThanOrEqual(1);
          expectCentered(metrics.medallion, metrics.orbitSvg, `${prefix} medallion vs svg box`);
          expectCentered(metrics.medallion, metrics.svgGraphics, `${prefix} medallion vs svg graphics`);
        }
      }

      for (const pip of metrics.pips) {
        expect(pip.ring).not.toBeNull();
        expect(pip.avatar).not.toBeNull();

        if (pip.ring && pip.avatar) expectCentered(pip.avatar, pip.ring, `${prefix} lineup pip`);
      }
    }
  }

  // Verify landscape and portrait images plus broken-portrait fallback on desktop and narrow screens.
  // The sample has two player seats; the second one serves the portrait first and a missing image afterwards.
  const portraits = {
    landscape: { key: "a".repeat(64), width: 800, height: 450, face: "face-200-27-400" },
    portrait: { key: "b".repeat(64), width: 450, height: 800, face: "face-112-48-225" },
    missing: { key: "c".repeat(64), width: 450, height: 800, face: "face-112-48-225" },
  };

  const avatars = [portraits.landscape, portraits.portrait];

  await page.unroute(lobbyUrl);
  await page.route(lobbyUrl, async (route) => {
    const response = await route.fetch();
    const payload: LobbyPayload = await response.json();
    const players: LobbySeatPayload[] = [];

    for (const seat of payload.seats) {
      if (seat.role === "player") players.push(seat);
    }

    for (const [index, avatar] of avatars.entries()) {
      if (players[index]) players[index].avatar = avatar;
    }

    await route.fulfill({ response, json: payload });
  });

  await page.route(`**/api/v1/media/img/${portraits.landscape.key}/*`, async (route) => {
    await route.fulfill({ status: 200, contentType: "image/svg+xml", body: makePortraitSvg(800, 450, "#2b4560") });
  });

  await page.route(`**/api/v1/media/img/${portraits.portrait.key}/*`, async (route) => {
    await route.fulfill({ status: 200, contentType: "image/svg+xml", body: makePortraitSvg(450, 800, "#5a2d43") });
  });

  await page.route(`**/api/v1/media/img/${portraits.missing.key}/*`, async (route) => {
    await route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ error: { code: "E_NOT_FOUND", message: "missing" } }) });
  });

  await page.goto(`/play/new/${versionId}#seats`);
  await expect(page.getByRole("button", { name: "开始这一局" })).toBeVisible();

  for (const viewport of [
    { width: 1280, height: 800 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    avatars[1] = portraits.portrait;
    await page.reload();
    await expect(page.getByRole("button", { name: "开始这一局" })).toBeVisible();

    for (const sample of [
      { name: "马长顺", ratio: 800 / 450 },
      { name: "方小满", ratio: 450 / 800 },
    ]) {
      await page.getByRole("button", { name: `查看 ${sample.name}`, exact: true }).click();
      const portrait = page.getByTestId("character-portrait");
      await expect(portrait).toBeVisible();
      await expect.poll(() => portrait.evaluate((el) => el instanceof HTMLImageElement && el.complete && el.naturalWidth > 0)).toBe(true);

      const imageMetrics = await page.evaluate(() => {
        const box = (element: Element | null): BoxMetrics | null => {
          if (!element) return null;
          const rect = element.getBoundingClientRect();

          return { cx: rect.x + rect.width / 2, cy: rect.y + rect.height / 2, width: rect.width, height: rect.height };
        };

        const img = document.querySelector("[data-testid='character-portrait']");
        const style = img ? getComputedStyle(img) : null;
        const loaded = img instanceof HTMLImageElement ? { w: img.naturalWidth, h: img.naturalHeight } : null;

        const pipImages = [...document.querySelectorAll("[data-testid='launch-bar-pip']")].map((pip) => {
          const avImg = pip.querySelector("[data-testid='avatar'] > img");

          return {
            ring: box(pip.querySelector("[data-testid='launch-bar-pip-ring']")),
            avatar: box(pip.querySelector("[data-testid='avatar']")),
            image: box(avImg),
            fit: avImg ? getComputedStyle(avImg).objectFit : null,
          };
        });

        return {
          visual: box(document.querySelector("[data-testid='spotlight-visual']")),
          portrait: box(img),
          fit: style?.objectFit ?? null,
          position: style?.objectPosition ?? null,
          loaded,
          pipImages,
        };
      });

      expect(imageMetrics.visual).not.toBeNull();
      expect(imageMetrics.portrait).not.toBeNull();
      expect(imageMetrics.fit).toBe("contain");
      expect(imageMetrics.position).toBe("50% 0%");
      expect(imageMetrics.loaded).not.toBeNull();

      if (imageMetrics.visual && imageMetrics.portrait && imageMetrics.loaded) {
        expectCentered(imageMetrics.portrait, imageMetrics.visual, `${String(viewport.width)}px ${sample.name} portrait`);
        expect(Math.abs(imageMetrics.loaded.w / imageMetrics.loaded.h - sample.ratio)).toBeLessThan(0.02);
      }

      for (const pip of imageMetrics.pipImages) {
        if (pip.ring && pip.avatar) expectCentered(pip.avatar, pip.ring, `${String(viewport.width)}px pip ring`);

        if (pip.avatar && pip.image) {
          expectCentered(pip.image, pip.avatar, `${String(viewport.width)}px pip img`);
          expect(pip.fit).toBe("cover");
        }
      }
    }

    // Broken portrait falls back to the centered crest.
    avatars[1] = portraits.missing;
    await page.reload();
    await page.getByRole("button", { name: "查看 方小满", exact: true }).click();
    await expect(page.locator("[data-testid='spotlight-orbit'][data-variant='diamond']")).toBeVisible();

    const fallback = await page.evaluate(() => {
      const box = (element: Element | null): BoxMetrics | null => {
        if (!element) return null;
        const rect = element.getBoundingClientRect();

        return { cx: rect.x + rect.width / 2, cy: rect.y + rect.height / 2, width: rect.width, height: rect.height };
      };

      return {
        medallion: box(document.querySelector("[data-testid='spotlight-medallion']")),
        orbitFrame: box(document.querySelector("[data-testid='spotlight-orbit-frame']")),
      };
    });

    expect(fallback.medallion).not.toBeNull();
    expect(fallback.orbitFrame).not.toBeNull();

    if (fallback.medallion && fallback.orbitFrame) {
      expectCentered(fallback.medallion, fallback.orbitFrame, `${String(viewport.width)}px fallback crest`);
    }
  }

  // Confirm role selection and start-game flow.
  await page.unrouteAll();
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.getByRole("button", { name: "查看 方小满", exact: true }).click();
  await page.getByRole("radiogroup", { name: "方小满由谁来" }).getByRole("radio", { name: "由我扮演", exact: true }).click();
  await expect(page.getByTestId("launch-bar-headline")).toHaveText("你扮演 方小满");
  await page.getByRole("button", { name: "开始这一局" }).click();
  await page.waitForURL(/\/play\/gam_/);
  await expect(page.getByRole("textbox", { name: "方小满说" })).toBeVisible();
  const gameId = /\/play\/(gam_[^/]+)$/u.exec(page.url())?.[1];

  if (gameId) {
    // The route can mount before the opening AI beat has finished writing its session.
    await expect.poll(async () => {
      const game = await (await request.get(`${API}/games/${gameId}`)).json();

      return game.busy === false && game.pending_speakers.length > 0;
    }).toBe(true);
    expect((await request.delete(`${API}/games/${gameId}`)).ok()).toBe(true);
  }
});
