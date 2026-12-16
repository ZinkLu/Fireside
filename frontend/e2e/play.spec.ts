import { expect, test, type Locator, type Page } from "@playwright/test";
import type { JsonObject } from "@fireside/domain";
import { API, awaitFloor, closePanel, collectRollStage, DESKTOP, openGame, openPanel, readToLatest, sampleVersion, watchErrors } from "./helpers";

interface SessionPayload {
  token: string;
}

interface GameEvents {
  events: { detail: { roll?: { reason: string; dice: number[] } } }[];
}

interface GameSeats {
  seats: { id: string; name: string; role: "gm" | "player" | "npc"; on_scene: boolean }[];
  pending_speakers?: string[];
}

const story = (page: Page) => page.getByRole("region", { name: "这一局的记录" });
const seatRow = (page: Page, name: string) => page.getByRole("list", { name: "座位列表", exact: true }).getByTestId("seat-card").filter({ hasText: name });
const presentSection = (page: Page) => page.getByTestId("panel-section").filter({ has: page.getByRole("heading", { name: "在场", exact: true }) });
const personaSection = (page: Page, scope: Page | Locator = page) => scope.getByTestId("panel-section").filter({ has: page.getByRole("heading", { name: "主持风格", exact: true }) });

/** The persona chosen when the game opened, shown with no way to change it. */
async function expectFixedPersona(section: Locator, persona: string) {
  await expect(section.getByText(persona)).toBeVisible();
  await expect(section.getByTestId("panel-section-meta")).toHaveText("开局时定下");
  await expect(section.getByRole("button")).toHaveCount(0);
  await expect(section.getByRole("textbox")).toHaveCount(0);
}

// Exact transform sequence from b7059152. Geometry and timing are deliberately asserted apart.
const BASELINE_D20_POSES = [
  "translate3d(0, 0, 0) scale(1) rotateX(0deg) rotateY(0deg) rotateZ(0deg)",
  "translate3d(0, 0, 0.3px) scale(1.015) rotateX(6deg) rotateY(-7deg) rotateZ(-1.8deg)",
  "translate3d(0, 0, 0.6px) scale(1.028) rotateX(-8deg) rotateY(9deg) rotateZ(2.4deg)",
  "translate3d(0, 0, 0.9px) scale(1.038) rotateX(10deg) rotateY(8deg) rotateZ(-3deg)",
  "translate3d(-0.2px, 0.15px, 1.2px) scale(1.045) rotateX(-12deg) rotateY(-12deg) rotateZ(3.6deg)",
  "translate3d(0.2px, -0.15px, 1.4px) scale(1.05) rotateX(13deg) rotateY(-11deg) rotateZ(-4deg)",
  "translate3d(-0.25px, -0.15px, 1.5px) scale(1.052) rotateX(-14deg) rotateY(14deg) rotateZ(4.5deg)",
  "translate3d(0.25px, 0.2px, 1.6px) scale(1.055) rotateX(15deg) rotateY(13deg) rotateZ(-4.8deg)",
  "translate3d(-0.25px, 0.2px, 1.7px) scale(1.058) rotateX(-16deg) rotateY(-15deg) rotateZ(5deg)",
  "translate3d(0.25px, -0.2px, 1.8px) scale(1.06) rotateX(16deg) rotateY(-14deg) rotateZ(-5deg)",
  "translate3d(-0.25px, -0.2px, 1.8px) scale(1.06) rotateX(-15deg) rotateY(16deg) rotateZ(5deg)",
  "translate3d(0.2px, 0.15px, 1.6px) scale(1.054) rotateX(13deg) rotateY(13deg) rotateZ(-4.2deg)",
  "translate3d(-0.15px, 0.1px, 1.3px) scale(1.046) rotateX(-11deg) rotateY(-11deg) rotateZ(3.4deg)",
  "translate3d(0.1px, -0.1px, 1px) scale(1.036) rotateX(9deg) rotateY(-8deg) rotateZ(-2.6deg)",
  "translate3d(0, 0, 0.7px) scale(1.026) rotateX(-6.5deg) rotateY(7deg) rotateZ(1.9deg)",
  "translate3d(0, 0, 0.4px) scale(1.016) rotateX(4.2deg) rotateY(4.5deg) rotateZ(-1.2deg)",
  "translate3d(0, 0, 0.2px) scale(1.008) rotateX(-2.2deg) rotateY(-2.4deg) rotateZ(0.6deg)",
  "translate3d(0, 0, 0) scale(1.002) rotateX(0.8deg) rotateY(1deg) rotateZ(-0.2deg)",
  "translate3d(0, 0, 0) scale(1) rotateX(0deg) rotateY(0deg) rotateZ(0deg)",
  "translate3d(0, 0, 0) scale(1) rotateX(0deg) rotateY(0deg) rotateZ(0deg)",
];

const BASELINE_D20_OFFSETS = [0, 0.105, 0.195, 0.265, 0.32, 0.358, 0.386, 0.409, 0.428, 0.444, 0.46, 0.48, 0.51, 0.55, 0.605, 0.675, 0.76, 0.855, 0.94, 1];
const RETIMED_D20_OFFSETS = [0, 0.05, 0.13, 0.21, 0.27, 0.305, 0.332, 0.355, 0.373, 0.4, 0.42, 0.44, 0.47, 0.51, 0.56, 0.63, 0.7, 0.82, 0.92, 1];
const TRANSPARENT = "rgba(0, 0, 0, 0)";

async function lobbyDieState(die: Locator) {
  return die.evaluate((element) => {
    const body = element.querySelector("[data-testid='d20-emblem-body']");
    const core = element.querySelector("[data-testid='d20-emblem-core']");
    const cube = element.querySelector("[data-testid='d20-emblem-cube']");

    if (!body || !core || !cube) throw new Error("The lobby die drawing is incomplete.");

    const rect = element.getBoundingClientRect();
    const bodyStyle = getComputedStyle(body);
    const coreStyle = getComputedStyle(core);

    return {
      width: rect.width,
      height: rect.height,
      bodyFill: bodyStyle.fill,
      bodyStroke: bodyStyle.stroke,
      bodyStrokeWidth: bodyStyle.strokeWidth,
      coreFill: coreStyle.fill,
      coreStroke: coreStyle.stroke,
      animations: element.getAnimations({ subtree: true }).length,
      transform: getComputedStyle(cube).transform,
    };
  });
}

function expectPoseMatrix(actual: number[], expected: number[]) {
  expect(actual).toHaveLength(expected.length);

  for (const [index, value] of actual.entries()) {
    expect(Math.abs(value - (expected[index] ?? 0))).toBeLessThanOrEqual(0.0001);
  }
}

async function sampleDieMotion(button: Locator) {
  const cube = button.getByTestId("d20-emblem-cube");
  await expect(cube).toHaveCSS("animation-name", "fs-d20-tremor-3d");
  await expect(cube).toHaveCSS("animation-duration", "1.8s");

  return cube.evaluate((element, baselinePoses) => {
    const animation = element.getAnimations()[0];
    const buttonElement = element.closest("button");
    const socket = element.parentElement;

    if (!animation || !buttonElement || !socket) throw new Error("The die tremor or button geometry is missing.");

    animation.pause();

    const box = (target: Element) => {
      const rect = target.getBoundingClientRect();

      return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
    };

    const matrixOf = (transform: string) => Array.from(
      new DOMMatrixReadOnly(transform).toFloat64Array(),
      value => Math.abs(value) < 0.000001 ? 0 : Number(value.toFixed(6)),
    );

    const keyframes = animation.effect instanceof KeyframeEffect
      ? animation.effect.getKeyframes().map(frame => ({
          offset: frame.offset,
          easing: frame.easing,
          transform: frame.transform,
          matrix: frame.transform ? matrixOf(frame.transform) : null,
        }))
      : [];

    return {
      artwork: element.innerHTML,
      duration: animation.effect?.getComputedTiming().duration,
      baselineMatrices: baselinePoses.map(matrixOf),
      keyframes,
      frames: keyframes.map((frame) => {
        if (frame.offset === null || !frame.transform) throw new Error("A tremor keyframe is missing its offset or transform.");

        const time = frame.offset * 1800;
        animation.currentTime = time;

        return {
          time,
          button: box(buttonElement),
          socket: box(socket),
          artwork: box(element),
          matrix: matrixOf(getComputedStyle(element).transform),
          poseMatrix: matrixOf(frame.transform),
        };
      }),
    };
  }, BASELINE_D20_POSES);
}

test("Lobby route states and baseline tremor geometry survive the shared die retiming @consumer", async ({ page: host, browser, request }, testInfo) => {
  const versionId = await sampleVersion(request);

  const friendContext = await browser.newContext({
    viewport: host.viewportSize() ?? DESKTOP.viewport,
    isMobile: testInfo.project.name === "mobile",
    hasTouch: testInfo.project.name === "mobile",
  });

  const friend = await friendContext.newPage();

  try {
    await host.goto("/");
    const homeLink = host.getByRole("link", { name: "大厅", exact: true });
    const homeDie = homeLink.getByTestId("dice-emblem");
    const homeCube = homeDie.getByTestId("d20-emblem-cube");
    await expect(homeLink).toHaveAttribute("aria-current", "page");
    await expect(homeDie).toBeVisible();
    await expect(homeLink.locator("[data-icon], canvas")).toHaveCount(0);
    await expect(homeCube).toHaveCSS("animation-name", "none");
    await expect(homeCube).toHaveCSS("transform", "none");
    const homeArtwork = await homeCube.evaluate(element => element.innerHTML);
    const activeDie = await lobbyDieState(homeDie);
    expect(activeDie).toMatchObject({
      width: 17,
      height: 17,
      bodyFill: TRANSPARENT,
      bodyStrokeWidth: "1.55px",
      coreStroke: activeDie.bodyStroke,
      coreFill: activeDie.bodyStroke,
      animations: 0,
      transform: "none",
    });
    await homeDie.screenshot({ path: testInfo.outputPath(`${testInfo.project.name}-lobby-active-17px.png`) });
    await host.evaluate(() => { document.documentElement.style.filter = "grayscale(1)"; });
    await homeDie.screenshot({ path: testInfo.outputPath(`${testInfo.project.name}-lobby-active-17px-grayscale.png`) });
    await host.evaluate(() => { document.documentElement.style.filter = ""; });

    await homeLink.hover();
    await host.waitForTimeout(200);
    expect(await lobbyDieState(homeDie)).toEqual(activeDie);
    await host.keyboard.press("Tab");
    await homeLink.focus();
    await expect(homeLink).toBeFocused();
    expect(await lobbyDieState(homeDie)).toEqual(activeDie);
    await host.screenshot({ path: testInfo.outputPath(`${testInfo.project.name}-lobby-active-route.png`), fullPage: true });

    await host.goto("/rules");
    await expect(homeLink).not.toHaveAttribute("aria-current", "page");
    const inactiveDie = await lobbyDieState(homeDie);
    expect(inactiveDie).toMatchObject({
      width: 17,
      height: 17,
      bodyFill: TRANSPARENT,
      bodyStrokeWidth: "1.3px",
      coreStroke: inactiveDie.bodyStroke,
      coreFill: TRANSPARENT,
      animations: 0,
      transform: "none",
    });
    expect(inactiveDie.bodyStroke).not.toBe(activeDie.bodyStroke);
    await homeDie.screenshot({ path: testInfo.outputPath(`${testInfo.project.name}-lobby-inactive-17px.png`) });
    await host.evaluate(() => { document.documentElement.style.filter = "grayscale(1)"; });
    await homeDie.screenshot({ path: testInfo.outputPath(`${testInfo.project.name}-lobby-inactive-17px-grayscale.png`) });
    await host.evaluate(() => { document.documentElement.style.filter = ""; });

    await homeLink.hover();
    expect(await lobbyDieState(homeDie)).toEqual(inactiveDie);
    await host.keyboard.press("Tab");
    await homeLink.focus();
    await expect(homeLink).toBeFocused();
    expect(await lobbyDieState(homeDie)).toEqual(inactiveDie);
    await host.screenshot({ path: testInfo.outputPath(`${testInfo.project.name}-lobby-inactive-route.png`), fullPage: true });

    await host.goto(`/play/new/${versionId}#seats`);
    await host.getByRole("button", { name: "查看 GM", exact: true }).click();
    await host.getByRole("radiogroup", { name: "GM由谁来" }).getByRole("radio", { name: "由我担任", exact: true }).click();
    await host.getByRole("button", { name: "查看 方小满", exact: true }).click();
    await host.getByRole("radiogroup", { name: "方小满由谁来" }).getByRole("radio", { name: "留给朋友", exact: true }).click();

    const launchButton = host.getByRole("button", { name: "开始这一局", exact: true });
    const launchEmblem = launchButton.locator("[data-testid='dice-emblem'][data-framed]");
    const launchCube = launchEmblem.getByTestId("d20-emblem-cube");
    const launchRing = launchEmblem.getByTestId("d20-emblem-ring");
    await expect(launchButton).toBeVisible();
    await expect(launchEmblem).toHaveAttribute("data-breathing", "true");
    await expect(launchButton.getByTestId("dice-emblem")).toHaveCount(1);
    await expect(launchRing).toHaveCSS("animation-name", "fs-d20-resonate");
    await expect(launchRing).toHaveCSS("animation-duration", "1.8s");
    const launchMotion = await sampleDieMotion(launchButton);
    expect(launchMotion.artwork).toBe(homeArtwork);
    expect(launchMotion.duration).toBe(1800);
    expect(launchMotion.keyframes.map(frame => frame.matrix)).toEqual(launchMotion.baselineMatrices);
    expect(launchMotion.keyframes.map(frame => frame.offset)).toEqual(RETIMED_D20_OFFSETS);
    expect(RETIMED_D20_OFFSETS).not.toEqual(BASELINE_D20_OFFSETS);
    expect(RETIMED_D20_OFFSETS[1]! * 1800).toBeLessThan(BASELINE_D20_OFFSETS[1]! * 2650);
    expect(RETIMED_D20_OFFSETS[10]! * 1800).toBeLessThan(BASELINE_D20_OFFSETS[10]! * 2650);
    expect((0.92 - 0.82) * 1800).toBeLessThan((0.94 - 0.855) * 2650);
    expect((1 - 0.92 + 0.05) * 1800).toBeLessThan((1 - 0.94 + 0.105) * 2650);

    for (const frame of launchMotion.frames) {
      expectPoseMatrix(frame.matrix, frame.poseMatrix);
      expect(frame.button).toEqual(launchMotion.frames[0]?.button);
      expect(frame.artwork.x).toBeGreaterThanOrEqual(frame.socket.x);
      expect(frame.artwork.y).toBeGreaterThanOrEqual(frame.socket.y);
      expect(frame.artwork.x + frame.artwork.width).toBeLessThanOrEqual(frame.socket.x + frame.socket.width);
      expect(frame.artwork.y + frame.artwork.height).toBeLessThanOrEqual(frame.socket.y + frame.socket.height);
    }

    expect(await host.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await expect(host.getByTestId("spotlight-visual")).toHaveCSS("opacity", "1");
    await expect(host.getByTestId("spotlight-visual")).toHaveCSS("filter", "blur(0px)");
    await host.screenshot({ path: testInfo.outputPath(`${testInfo.project.name}-launch-retimed-tremor.png`), fullPage: true });

    await host.emulateMedia({ reducedMotion: "reduce" });
    await expect(launchCube).toHaveCSS("animation-name", "none");
    await expect(launchRing).toHaveCSS("animation-name", "none");
    await expect(launchCube).toHaveCSS("transform", "none");
    await host.screenshot({ path: testInfo.outputPath(`${testInfo.project.name}-launch-reduced-motion.png`), fullPage: true });
    await host.emulateMedia({ reducedMotion: "no-preference" });

    let allowLaunch = () => {};
    const launchGate = new Promise<void>((resolve) => { allowLaunch = resolve; });
    await host.route("**/api/v1/module-versions/*/games", async (route) => {
      await launchGate;
      await route.continue();
    });
    await host.keyboard.press("Tab");
    await launchButton.focus();
    await expect(launchButton).toBeFocused();
    await expect(launchButton).toHaveCSS("outline-style", "solid");
    await launchButton.press("Enter");
    await expect(launchButton).toBeDisabled();
    await expect(launchButton).toHaveAttribute("aria-busy", "true");
    await expect(launchEmblem).toHaveAttribute("data-busy", "true");
    await expect(launchCube).toHaveCSS("animation-name", "fs-d20-busy-3d");
    allowLaunch();
    await host.waitForURL(/\/play\/gam_/);

    await openPanel(host, "座位");
    await seatRow(host, "方小满").getByRole("radio", { name: "留给朋友", exact: true }).click();
    const link = await host.getByLabel("邀请链接").inputValue();
    await friend.goto(link);
    await friend.getByLabel("你的名字").fill("小林");
    await friend.getByRole("button", { name: "加入对局" }).click();
    await friend.waitForURL(/\/play\/gam_/);

    await openPanel(host, "GM");
    await host.getByRole("button", { name: "方小满的操作" }).click();
    await host.getByRole("menuitem", { name: "请掷骰" }).click();
    await host.getByLabel("为了什么").fill("察看门闩");
    await host.getByLabel("骰式", { exact: true }).fill("1d20+4");
    await host.getByRole("button", { name: "发出请求" }).click();

    const prompt = friend.getByRole("region", { name: "轮到你掷骰" });
    const rollButton = prompt.getByRole("button", { name: "掷 1d20+4", exact: true });
    const rollEmblem = rollButton.locator("[data-testid='dice-emblem'][data-framed]");
    const rollCube = rollEmblem.getByTestId("d20-emblem-cube");
    const rollRing = rollEmblem.getByTestId("d20-emblem-ring");
    await expect(rollButton).toBeVisible();
    await expect(rollEmblem).toHaveAttribute("data-breathing", "true");
    const rollMotion = await sampleDieMotion(rollButton);
    expect(rollMotion.artwork).toBe(homeArtwork);
    expect(rollMotion.duration).toBe(launchMotion.duration);
    expect(rollMotion.keyframes.map(frame => frame.matrix)).toEqual(rollMotion.baselineMatrices);
    expect(rollMotion.keyframes.map(frame => frame.offset)).toEqual(RETIMED_D20_OFFSETS);
    expect(rollMotion.keyframes).toEqual(launchMotion.keyframes);

    for (const frame of rollMotion.frames) expectPoseMatrix(frame.matrix, frame.poseMatrix);

    expect(rollMotion.frames.map(frame => ({ time: frame.time, matrix: frame.matrix })))
      .toEqual(launchMotion.frames.map(frame => ({ time: frame.time, matrix: frame.matrix })));
    await friend.screenshot({ path: testInfo.outputPath(`${testInfo.project.name}-gm-requested-roll-retimed-tremor.png`), fullPage: true });

    await friend.emulateMedia({ reducedMotion: "reduce" });
    await expect(rollCube).toHaveCSS("animation-name", "none");
    await expect(rollRing).toHaveCSS("animation-name", "none");
    await expect(rollCube).toHaveCSS("transform", "none");
    await friend.emulateMedia({ reducedMotion: "no-preference" });

    let allowRoll = () => {};
    const rollGate = new Promise<void>((resolve) => { allowRoll = resolve; });
    await friend.route("**/api/v1/games/*/rolls", async (route) => {
      await rollGate;
      await route.continue();
    });
    await rollButton.click();
    await expect(rollButton).toBeDisabled();
    await expect(rollButton).toHaveAttribute("aria-busy", "true");
    await expect(rollEmblem).toHaveAttribute("data-busy", "true");
    await expect(rollCube).toHaveCSS("animation-name", "fs-d20-busy-3d");
    allowRoll();
    await Promise.all([collectRollStage(friend), collectRollStage(host)]);

    const gameId = new URL(friend.url()).pathname.split("/").at(-1);
    const record: GameEvents = await (await request.get(`${API}/games/${gameId}/events`)).json();
    expect(record.events.find(event => event.detail.roll?.reason === "察看门闩")?.detail.roll?.dice).toHaveLength(1);
  } finally {
    await friendContext.close();
  }
});

test("Install a sample to play with AI, write a note and whisper to the GM", async ({ page, request }) => {
  const errors = watchErrors(page);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "全部冒险", exact: true })).toBeVisible();
  const cardAction = page.getByRole("button", { name: "安装并开一局" }).or(page.getByRole("link", { name: "开一局", exact: true }));
  const card = page.getByRole("article").filter({ hasText: "春风亭·雪夜刀" }).filter({ has: cardAction }).first();
  await card.getByRole("button", { name: "安装并开一局" }).or(card.getByRole("link", { name: "开一局" })).click();
  await page.waitForURL(/\/play\/new\//);
  await page.getByRole("link", { name: "选择角色", exact: true }).click();
  await page.getByRole("button", { name: "查看 方小满", exact: true }).click();
  await page.getByRole("radiogroup", { name: "方小满由谁来" }).getByRole("radio", { name: "由我扮演", exact: true }).click();
  await page.getByRole("button", { name: "开始这一局" }).click();
  await page.waitForURL(/\/play\/gam_/);

  await expect(story(page).locator("[data-testid='narration'] p").first()).toHaveText(/\S+/);
  await expect(page.getByRole("tab", { name: "模组" })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "GM", exact: true })).toHaveCount(0);

  await openPanel(page, "人物");
  const sheet = page.getByRole("region", { name: "方小满的人物文档" });
  await sheet.getByText("人物小传", { exact: true }).click();
  await expect(sheet.getByText(/你是南边县城镖局出身/)).toBeVisible();
  // The Narrator calls on the cast; read the opening beats once this seat holds the floor.
  const gameId = page.url().split("/").at(-1)!;
  await awaitFloor(request, gameId, "方小满");
  await readToLatest(page, gameId);
  const before = await story(page).locator("[data-testid='story-lines'] > *").count();
  await page.getByRole("textbox", { name: "方小满说" }).fill("贺七，你为何坐在楼上？");
  await page.getByRole("form", { name: "发言" }).getByRole("button", { name: "发送" }).click();
  await expect(story(page).getByText("贺七，你为何坐在楼上？")).toBeVisible();
  await expect.poll(() => story(page).locator("[data-testid='story-lines'] > *").count(), { timeout: 20_000 }).toBeGreaterThan(before + 1);

  await openPanel(page, "自由笔记本");
  const playerNoteBox = page.getByRole("textbox", { name: "笔记正文" });
  await playerNoteBox.click();
  await page.keyboard.type("后院门从里面闩着。");
  await expect(page.getByRole("status", { name: "已自动保存" })).toBeVisible();
  await expect(playerNoteBox).toContainText("后院门从里面闩着。");

  await openPanel(page, "私信");
  await page.getByLabel("私信内容").fill("我能看一眼桌上的刀鞘吗？");
  await page.getByTestId("whisper-input").getByRole("button", { name: "发送私信" }).click();
  // The realtime echo may land before the response clears the input; wait for the clear first.
  await expect(page.getByLabel("私信内容")).toHaveValue("");
  await expect(page.getByText("我能看一眼桌上的刀鞘吗？")).toBeVisible();
  await expect(story(page).getByText("我能看一眼桌上的刀鞘吗？")).toHaveCount(0);

  const leftHandle = page.getByRole("separator", { name: "调整左栏宽度" });
  const rightHandle = page.getByRole("separator", { name: "调整右栏宽度" });
  const leftBox = await leftHandle.boundingBox();
  const rightBox = await rightHandle.boundingBox();
  expect(leftBox).not.toBeNull();
  expect(rightBox).not.toBeNull();

  // Compress left wing by 60px and widen right wing by 40px.
  await page.mouse.move(leftBox!.x + leftBox!.width / 2, leftBox!.y + 120);
  await page.mouse.down();
  await page.mouse.move(leftBox!.x + leftBox!.width / 2 - 60, leftBox!.y + 120, { steps: 4 });
  await page.mouse.up();
  await expect(leftHandle).toHaveAttribute("aria-valuenow", "260");

  await page.mouse.move(rightBox!.x + rightBox!.width / 2, rightBox!.y + 120);
  await page.mouse.down();
  await page.mouse.move(rightBox!.x + rightBox!.width / 2 - 40, rightBox!.y + 120, { steps: 4 });
  await page.mouse.up();
  await expect(rightHandle).toHaveAttribute("aria-valuenow", "372");

  await page.reload();
  await expect(story(page).getByText("贺七，你为何坐在楼上？")).toBeVisible();
  await expect(page.getByRole("separator", { name: "调整左栏宽度" })).toHaveAttribute("aria-valuenow", "260");
  await expect(page.getByRole("separator", { name: "调整右栏宽度" })).toHaveAttribute("aria-valuenow", "372");

  await page.getByRole("separator", { name: "调整左栏宽度" }).dblclick();
  await expect(page.getByRole("separator", { name: "调整左栏宽度" })).toHaveAttribute("aria-valuenow", "320");
  expect(errors).toEqual([]);
});

test("Seat changes clear previous private messages and limit trace access @consumer", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();
  const errors = watchErrors(host);
  await openGame(host, versionId, { "马长顺": "me", "方小满": "open" });
  await host.getByRole("button", { name: "牌桌选项" }).click();
  await expect(host.getByRole("button", { name: "调用记录" })).toHaveCount(0);
  await host.keyboard.press("Escape");

  await openPanel(host, "座位");
  await seatRow(host, "方小满").getByRole("radio", { name: "留给朋友", exact: true }).click();
  await friend.goto(await host.getByLabel("邀请链接").inputValue());
  await friend.getByLabel("你的名字").fill("小林");
  await friend.getByRole("button", { name: "加入对局" }).click();
  await friend.waitForURL(/\/play\/gam_/);
  await openPanel(friend, "私信");
  await friend.getByLabel("私信内容").fill("这句只给 GM。");
  await friend.getByTestId("whisper-input").getByRole("button", { name: "发送私信" }).click();
  await expect(friend.getByLabel("私信内容")).toHaveValue("");
  await expect(friend.getByText("这句只给 GM。")).toBeVisible();

  await host.getByRole("radiogroup", { name: "马长顺由谁来" }).getByRole("radio", { name: "AI", exact: true }).click();
  await closePanel(host);
  await host.getByRole("button", { name: "牌桌选项" }).click();
  await expect(host.getByRole("button", { name: "调用记录" })).toBeVisible();
  await host.keyboard.press("Escape");
  await openPanel(host, "私信");
  await expect(host.getByText("这句只给 GM。").first()).toBeVisible();

  await openPanel(host, "座位");
  await host.getByRole("button", { name: /^其他 NPC/ }).click();
  await host.getByRole("radiogroup", { name: "冯二娘由谁来" }).getByRole("radio", { name: "由我扮演", exact: true }).click();
  await closePanel(host);
  await expect(host.getByRole("textbox", { name: "冯二娘说" })).toBeVisible();
  await openPanel(host, "私信");
  await expect(host.getByLabel("私信内容")).toBeVisible();
  await expect(host.getByText("这句只给 GM。")).toHaveCount(0);
  await host.getByRole("button", { name: "牌桌选项" }).click();
  await expect(host.getByRole("button", { name: "调用记录" })).toHaveCount(0);
  await host.keyboard.press("Escape");
  expect(errors).toEqual([]);
  await hostContext.close();
});

test("A GM persona chosen in the lobby is fixed for the game: the seated owner reads it and guests never see it", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();
  const errors = watchErrors(host);
  await host.goto(`/play/new/${versionId}#seats`);
  await host.getByRole("button", { name: "查看 GM", exact: true }).click();
  await expect(host.getByText("沿用默认的主持风格")).toBeVisible();
  await host.getByRole("button", { name: "调整风格" }).click();
  const lobbyPersona = host.getByRole("dialog", { name: "主持风格" });
  await expect(lobbyPersona.getByText(/开局后这一局就一直用它，不能再改。/)).toBeVisible();
  await lobbyPersona.getByLabel("风格说明").fill("冷峻简洁，多写风雪声。");
  await lobbyPersona.getByRole("button", { name: "确定" }).click();
  await expect(lobbyPersona).toHaveCount(0);
  await expect(host.getByText("这一局用你写的主持风格")).toBeVisible();
  await expect(host.getByText(/自定主持风格/)).toBeVisible();

  for (const [seat, choice] of [["马长顺", "由我扮演"], ["方小满", "留给朋友"]] as const) {
    await host.getByRole("button", { name: `查看 ${seat}`, exact: true }).click();
    await host.getByRole("radiogroup", { name: `${seat}由谁来` }).getByRole("radio", { name: choice, exact: true }).click();
  }

  await host.getByRole("button", { name: "开始这一局" }).click();
  await host.waitForURL(/\/play\/gam_/);
  const gameId = host.url().split("/").at(-1)!;

  const ownerView = async () => {
    const view: { gm: object | null; gm_persona: string | null } = await (await request.get(`${API}/games/${gameId}`)).json();

    return view;
  };

  expect(await ownerView()).toMatchObject({ gm: null, gm_persona: "冷峻简洁，多写风雪声。" });
  // The seated owner gets the persona, never the GM desk.
  await expect(host.getByRole("tab", { name: "GM", exact: true })).toHaveCount(0);
  await expect(host.getByText("幕后简报")).toHaveCount(0);

  await openPanel(host, "座位");
  const seats = host.getByRole("dialog", { name: "座位与邀请" });
  await expectFixedPersona(personaSection(host, seats), "冷峻简洁，多写风雪声。");
  // Nothing changes the persona once the game is open: the route that did is gone.
  const edit = await request.put(`${API}/games/${gameId}/gm-persona`, { data: { persona: "温和耐心，多给提示。" } });
  expect(edit.status()).toBe(404);
  expect(await ownerView()).toMatchObject({ gm: null, gm_persona: "冷峻简洁，多写风雪声。" });

  await seatRow(host, "方小满").getByRole("radio", { name: "留给朋友", exact: true }).click();
  await friend.goto(await host.getByLabel("邀请链接").inputValue());
  await friend.getByLabel("你的名字").fill("小林");
  await friend.getByRole("button", { name: "加入对局" }).click();
  await friend.waitForURL(/\/play\/gam_/);
  await readToLatest(friend, gameId);
  await expect(friend.getByRole("textbox", { name: "方小满说" })).toBeVisible();
  await expect(friend.getByRole("button", { name: "座位与邀请" })).toHaveCount(0);
  await expect(friend.getByText("冷峻简洁，多写风雪声。")).toHaveCount(0);

  const guestView = await friend.evaluate(async (id) => {
    const session = Object.values({ ...sessionStorage }).find((value) => value.includes("token"));
    const stored: SessionPayload | null = session ? JSON.parse(session) : null;
    const response = await fetch(`/api/v1/games/${id}`, { headers: { Authorization: `Bearer ${stored ? stored.token : ""}` } });
    const view: { gm: object | null; gm_persona: string | null } = await response.json();

    return view;
  }, gameId);

  expect(guestView).toMatchObject({ gm: null, gm_persona: null });
  expect(errors).toEqual([]);
  await hostContext.close();
});

test("The GM desk and the ended game's archive show the persona fixed at the opening, read-only", async ({ page, request }) => {
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);

  const opened = await request.post(`${API}/module-versions/${versionId}/games`, {
    data: { gm_persona: "冷峻简洁，多写风雪声。", seats: [{ occupant: "me", role: "gm" }] },
  });

  expect(opened.status(), await opened.text()).toBe(201);
  const { id: gameId }: { id: string } = await opened.json();

  await page.goto(`/play/${gameId}`);
  await openPanel(page, "GM");
  await expectFixedPersona(personaSection(page), "冷峻简洁，多写风雪声。");

  expect((await request.post(`${API}/games/${gameId}/end`, { data: {} })).ok()).toBe(true);
  await page.reload();
  await openPanel(page, "本局档案");
  await expectFixedPersona(personaSection(page), "冷峻简洁，多写风雪声。");
  expect(errors).toEqual([]);
});

test("The trace list names the purpose of every AI call", async ({ page, request }) => {
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);
  const lobby: { seats: { name: string; role: string }[] } = await (await request.get(`${API}/module-versions/${versionId}/lobby`)).json();
  const firstPlayer = lobby.seats.find((seat) => seat.role === "player")!.name;
  // Leave the default seat to AI so the owner observes and may open the traces.
  const url = await openGame(page, versionId, { [firstPlayer]: "ai" });
  const gameId = new URL(url).pathname.split("/").at(-1)!;

  await expect.poll(async () => {
    const traces: { purpose: string }[] = await (await request.get(`${API}/games/${gameId}/agent-traces`)).json();
    const purposes = new Set(traces.map((trace) => trace.purpose));

    return purposes.has("gm_turn") && purposes.has("gm_prep") && purposes.has("seat_turn");
  }, { timeout: 20_000 }).toBe(true);

  await page.getByRole("button", { name: "牌桌选项" }).click();
  await page.getByRole("button", { name: "调用记录" }).click();
  const traces = page.getByRole("dialog", { name: "调用记录" });

  // Narrator beats, Director runs and AI seats all run as agents, but each call says what it was for.
  for (const label of ["旁白回应", "幕后准备", "AI 座位发言"]) {
    await expect(traces.getByText(label, { exact: true }).first()).toBeVisible();
  }

  expect(errors).toEqual([]);
});

test("An invited player joins, rolls and receives clues from the human GM @consumer", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();
  const hostErrors = watchErrors(host);
  const friendErrors = watchErrors(friend, [/403 GET .*\/api\/v1\/worlds$/]);
  await openGame(host, versionId, { GM: "me", "方小满": "open" });

  await openPanel(host, "座位");
  await seatRow(host, "方小满").getByRole("radio", { name: "留给朋友", exact: true }).click();
  const link = await host.getByLabel("邀请链接").inputValue();

  await friend.goto(link);
  await friend.getByLabel("你的名字").fill("小林");
  await friend.getByRole("button", { name: "加入对局" }).click();
  await friend.waitForURL(/\/play\/gam_/);
  const gameId = new URL(friend.url()).pathname.split("/").at(-1) ?? "";
  await readToLatest(friend, gameId);
  await expect(friend.getByRole("textbox", { name: "方小满说" })).toBeVisible();
  await expect(seatRow(host, "方小满")).toContainText("小林");

  await friend.goto("/worlds");
  await friend.waitForURL(/\/play\/gam_/);

  const denied = await friend.evaluate(async () => {
    const session = Object.values({ ...sessionStorage }).find((value) => value.includes("token"));
    const stored: SessionPayload | null = session ? JSON.parse(session) : null;
    const token = stored ? stored.token : "";

    return (await fetch("/api/v1/worlds", { headers: { Authorization: `Bearer ${token}` } })).status;
  });

  expect(denied).toBe(403);

  // A seated player may draft at any time but speaks only once the GM gives them the floor.
  const send = friend.getByRole("form", { name: "发言" }).getByRole("button", { name: "发送" });
  await friend.getByRole("textbox", { name: "方小满说" }).fill("我去看看后院的门闩。");
  await expect(send).toBeDisabled();
  await openPanel(host, "GM");
  await host.getByTestId("seat-card").filter({ hasText: "方小满" }).getByRole("button", { name: "点名", exact: true }).click();
  await expect(send).toBeEnabled();
  await send.click();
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
  await openPanel(host, "主持记录");
  const gmNoteBox = host.getByRole("textbox", { name: "笔记正文" });
  await gmNoteBox.click();
  await host.keyboard.type("雪停之前 [1/4]：天亮贺七离开");
  await expect(host.getByRole("status", { name: "已自动保存" })).toBeVisible();
  await expect(gmNoteBox).toContainText("雪停之前 [1/4]：天亮贺七离开");
  await openPanel(host, "GM");

  await host.getByRole("button", { name: "方小满的操作" }).click();
  await host.getByRole("menuitem", { name: "请掷骰" }).click();
  await expect(host.getByLabel("为了什么（可选）")).toHaveValue("");
  await host.getByLabel("骰式", { exact: true }).fill("1d8");
  await host.getByRole("button", { name: "发出请求" }).click();
  const prompt = friend.getByRole("region", { name: "轮到你掷骰" });
  await expect(prompt.getByRole("heading")).toHaveText("检定");
  await friend.getByRole("button", { name: /^掷 / }).click();
  await Promise.all([collectRollStage(friend), collectRollStage(host)]);
  await expect(story(friend).getByTestId("roll-result")).toHaveAccessibleName(/^方小满 · 结果 \d+$/);

  const record: GameEvents = await (await request.get(`${API}/games/${gameId}/events`)).json();

  const roll = record.events.find(event => event.detail.roll?.reason === "")?.detail.roll;
  expect(roll?.dice).toHaveLength(1);
  await expect(story(friend).getByRole("img", { name: `D8，${String(roll?.dice[0])} 点` })).toBeVisible();

  await host.getByRole("button", { name: "方小满的操作" }).click();
  await host.getByRole("menuitem", { name: "透露信息" }).click();
  await host.getByLabel("标题").fill("窗台无雪");
  await host.getByLabel("内容").fill("窗台上的积雪像是被袖风扫净的。");
  await host.getByRole("button", { name: "透露", exact: true }).click();
  await openPanel(friend, "自由笔记本");
  const revealed = friend.getByTestId("notebook-clue").filter({ hasText: "窗台无雪" });
  await expect(revealed).toBeVisible();
  await expect(revealed.getByRole("heading", { name: "窗台无雪" })).toBeVisible();
  await expect(revealed).toContainText("窗台上的积雪像是被袖风扫净的。");
  await closePanel(friend);

  await openPanel(host, "座位");
  await host.getByRole("radiogroup", { name: "方小满由谁来" }).getByRole("radio", { name: "AI", exact: true }).click();
  await expect(friend.getByRole("heading", { name: "这个座位换人了" })).toBeVisible({ timeout: 20_000 });

  await openPanel(host, "GM");
  await host.getByRole("button", { name: "结束这一局" }).click();
  await host.getByRole("button", { name: "结束这一局" }).last().click();
  await expect(host.getByRole("textbox", { name: "GM 说" })).toHaveCount(0);
  await expect(host.getByRole("heading", { name: "这一局结束了" }).or(host.getByText("这一局结束了").first())).toBeVisible();
  await expect(host.locator("[data-testid='ended-recap'] [data-testid='ended-mark']")).toBeVisible();

  expect(hostErrors).toEqual([]);
  // Requests in flight when the seat changes hands are refused once the guest's credentials are revoked.
  expect(friendErrors.filter((line) => !/40[13] (GET|PUT) .*\/games\//.test(line))).toEqual([]);
  await hostContext.close();
});

test("Staying silent on a turn works on mobile, shows in the story and preserves the player draft @consumer", async ({ page: friend, browser, request }) => {
  const versionId = await sampleVersion(request);
  const hostContext = await browser.newContext(DESKTOP);
  const host = await hostContext.newPage();

  try {
    await friend.setViewportSize({ width: 390, height: 844 });
    const url = await openGame(host, versionId, { GM: "me", "方小满": "open", "马长顺": "open" });
    const gameId = url.split("/").at(-1)!;
    await openPanel(host, "座位");
    await seatRow(host, "方小满").getByRole("radio", { name: "留给朋友", exact: true }).click();
    await friend.goto(await host.getByLabel("邀请链接").inputValue());
    await friend.getByLabel("你的名字").fill("手机玩家");
    await friend.getByRole("button", { name: "加入对局" }).click();
    await friend.waitForURL(/\/play\/gam_/);

    const game: GameSeats = await (await request.get(`${API}/games/${gameId}`)).json();
    const mine = game.seats.find(seat => seat.name === "方小满")!.id;
    const other = game.seats.find(seat => seat.name === "马长顺")!.id;
    expect((await request.post(`${API}/games/${gameId}/call`, { data: { seat_ids: [mine, other] } })).ok()).toBe(true);

    const speech = friend.getByRole("textbox", { name: "方小满说" });
    await speech.fill("这段草稿在沉默后继续写");
    const silent = friend.getByRole("button", { name: "沉默", exact: true });
    await expect(silent).toBeVisible();
    const passed = friend.waitForResponse(response => response.url().endsWith(`/games/${gameId}/pass`) && response.request().method() === "POST");
    await silent.click();
    expect((await passed).status()).toBe(200);
    await expect(speech).toHaveValue("这段草稿在沉默后继续写");
    // The silence stays in the scene: everyone present reads it as a stage cue.
    await expect(story(friend).getByText("方小满沉默不语。")).toBeVisible();
    await expect(story(host).getByText("方小满沉默不语。")).toBeVisible();
    await expect.poll(async () => {
      const current: GameSeats = await (await request.get(`${API}/games/${gameId}`)).json();

      return current.pending_speakers;
    }).toEqual([other]);
  } finally {
    await hostContext.close();
  }
});

test("Page back from the latest story records to older events", async ({ page, request }) => {
  test.setTimeout(100_000);
  const versionId = await sampleVersion(request);
  const url = await openGame(page, versionId, { GM: "me" });
  const gameId = url.split("/").at(-1) ?? "";

  // Seed the history before connecting a realtime viewer to the table.
  await page.goto("about:blank");

  for (let index = 0; index < 505; index += 1) {
    const posted = await request.post(`${API}/games/${gameId}/narration`, { data: { text: `第 ${String(index)} 段。`, client_key: `line-${String(index)}` } });
    expect(posted.ok()).toBe(true);
  }

  await page.goto(url);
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
    const url = await openGame(host, version, {GM: "me", "方小满": "open"});
    const id = new URL(url).pathname.split("/").at(-1)!;

    const action = async (route: string, body: JsonObject) => {
      const response = await request.post(`${API}/games/${id}/${route}`, {data: body});
      expect(response.ok(), await response.text()).toBe(true);
    };

    await openPanel(host, "座位");
    await seatRow(host, "方小满").getByRole("radio", { name: "留给朋友", exact: true }).click();
    await friend.goto(await host.getByLabel("邀请链接").inputValue());
    await friend.getByLabel("你的名字").fill("阿晴");
    await friend.getByRole("button", { name: "加入对局" }).click();
    await friend.waitForURL(/\/play\/gam_/);
    const game: GameSeats = await (await request.get(`${API}/games/${id}`)).json();
    const friendSeat = game.seats.find(s => s.name === "方小满")!.id;
    const others = game.seats.filter(s => s.role === "player" && s.id !== friendSeat).map(s => s.id);
    await action("scene", {title:"庭院", members:others});
    await action("narration", {text:"庭院的雪封住了窗台。"});
    await action("scene", {title:"灯塔", members:[...others, friendSeat]});
    await action("narration", {text:"塔顶出现一盏红灯。"});
    await expect(story(friend).getByText("塔顶出现一盏红灯。")).toBeVisible();
    await expect(story(host).getByText("庭院的雪封住了窗台。")).toBeVisible();
    await expect(story(friend).getByText("庭院的雪封住了窗台。")).toHaveCount(0);
    await action("gm-rolls", {actor:"守灯人", formula:"1d6", target:4, reason:"暗中察看门闩", secret:true});
    await collectRollStage(host);
    await expect(story(host).getByText("暗中察看门闩")).toBeVisible();
    await expect(story(friend).getByText("GM 在帷幕后掷了骰。")).toBeVisible();
    await expect(story(friend).getByText("暗中察看门闩")).toHaveCount(0);
    await action("pace", {pace:"paused"});
    await openPanel(friend, "场外讨论");
    await friend.getByLabel("场外消息").fill("暂停时可以商量规则吗？");
    await friend.getByRole("region", { name: "场外讨论" }).getByRole("button", { name: "发送讨论" }).click();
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
    const url = await openGame(host, versionId, { GM: "ai", "马长顺": "ai", "方小满": "open" });
    const gameId = new URL(url).pathname.split("/").at(-1)!;
    await openPanel(host, "座位");
    await seatRow(host, "方小满").getByRole("radio", { name: "留给朋友", exact: true }).click();
    await player.goto(await host.getByLabel("邀请链接").inputValue());
    await player.getByLabel("你的名字").fill("同局玩家");
    await player.getByRole("button", { name: "加入对局" }).click();
    await player.waitForURL(new RegExp(`/play/${gameId}$`));
    // The Narrator's opening reaches this seat's floor; read its beats so the composer returns.
    await awaitFloor(request, gameId, "方小满");
    await readToLatest(player, gameId);
    await expect(player.getByRole("textbox", { name: "方小满说" })).toBeVisible();

    const game: GameSeats = await (await request.get(`${API}/games/${gameId}`)).json();
    const present = game.seats.filter(seat => seat.role === "gm" || seat.on_scene).length;
    expect(game.seats).toHaveLength(7);
    expect(present).toBe(3);
    expect(game.seats.filter(seat => seat.role === "npc" && !seat.on_scene)).toHaveLength(4);

    const hostCast = presentSection(host);
    await expect(hostCast.getByTestId("panel-section-meta")).toHaveText("3");
    await expect(hostCast.getByTestId("cast-row")).toHaveCount(7);
    await expect(hostCast.locator("[data-testid='cast-row'][data-away]")).toHaveCount(4);

    const sceneButton = player.getByRole("button", { name: "场景与在场人物", exact: true });

    if (await sceneButton.isVisible()) await sceneButton.click();

    const playerCast = presentSection(player);
    await expect(playerCast.getByTestId("panel-section-meta")).toHaveText("3");
    await expect(playerCast.getByTestId("cast-row")).toHaveCount(3);
    await expect(playerCast.locator("[data-testid='cast-row'][data-away]")).toHaveCount(0);
  } finally {
    await hostContext.close();
  }
});
