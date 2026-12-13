import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { API, collectRollStage, openGame, openPanel, sampleVersion, watchErrors } from "./helpers";

interface WorldSummary {
  id: string;
  rules: string;
}

interface DirectoryEntry {
  id: string;
  name: string;
}

test("Reading mode, QuickOpen highlights, assistant starter chips, and rule sandbox disclosure work end-to-end", async ({ page, request }) => {
  const errors = watchErrors(page);
  await sampleVersion(request);

  // SRD public reference world defaults to reading mode: format bar hidden, 68ch Latin measure, duplicate H1 folded.
  const worlds: WorldSummary[] = await (await request.get(`${API}/worlds`)).json();
  const srd = worlds.find((w) => w.rules === "dnd5e_srd")!;
  const directory: DirectoryEntry[] = await (await request.get(`${API}/worlds/${srd.id}/document-directory`)).json();
  const aboleth = directory.find((d) => d.name === "Aboleth")!;

  await page.goto(`/worlds/${srd.id}?doc=${aboleth.id}`);
  await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue("Aboleth");
  await expect(page.getByRole("toolbar", { name: "正文格式" })).toHaveCount(0);
  const editorShell = page.getByTestId("document-editor");
  await expect(editorShell).toHaveAttribute("data-measure", "latin");
  await expect(editorShell).toHaveAttribute("data-folded-title", "true");

  // Selection toolbar ("问助手") remains available in read-only mode.
  const body = page.getByTestId("document-text");
  await body.locator("p em").first().dblclick();
  const selectionToolbar = page.getByRole("toolbar", { name: "选区操作" });
  await expect(selectionToolbar).toBeVisible();
  await expect(selectionToolbar.getByRole("button", { name: "问助手" })).toBeVisible();
  await expect(selectionToolbar.getByRole("button", { name: "新建词条并链接" })).toHaveCount(0);

  // Assistant empty state displays context-aware greeting and rounded suggestion chips.
  await page.getByRole("button", { name: "打开创作助手" }).click();
  const panel = page.getByRole("complementary", { name: "创作助手" });
  await expect(panel.getByRole("heading", { name: "正在翻阅《Aboleth》，想从哪开始？" })).toBeVisible();
  await expect(panel.getByTestId("authoring-starter-chip").first()).toBeVisible();
  await panel.getByRole("button", { name: "收起创作助手" }).click();

  // QuickOpen highlights matched keyword and renders bottom shortcut footer.
  await page.keyboard.press("Control+k");
  const palette = page.getByRole("combobox", { name: "搜索文件和正文" });
  await palette.fill("Aboleth");
  await expect(page.getByTestId("quick-open-match").first()).toHaveText(/aboleth/i);
  await expect(page.getByTestId("quick-open-help")).toContainText("移动");
  await expect(page.getByTestId("quick-open-help")).toContainText("打开");
  await page.keyboard.press("Escape");

  // Rule sandbox collapses <=1 attribute inside Disclosure and offers formula presets.
  await page.goto("/rules/dnd5e_srd");
  await page.getByRole("button", { name: "规则试跑" }).click();
  const sandbox = page.getByRole("dialog", { name: "规则试跑" });
  const attrsDisclosure = sandbox.locator("details[data-testid='rule-sandbox-attrs']");
  await expect(attrsDisclosure).toBeVisible();
  await expect(attrsDisclosure).not.toHaveAttribute("open", "");
  await sandbox.getByRole("button", { name: "查看全部属性" }).click();
  await expect(sandbox.getByLabel("算式")).toHaveValue(/docs\[/);

  expect(errors).toEqual([]);
});

test("Table narrative empty states and end-of-game recap summarize events and export transcript", async ({ page, request }) => {
  const errors = watchErrors(page);
  const versionId = await sampleVersion(request);
  const url = await openGame(page, versionId, { GM: "me" });
  const gameId = new URL(url).pathname.split("/").at(-1)!;

  // Empty states in OOC discussion and dark direct-write notebook.
  await openPanel(page, "场外讨论");
  await expect(page.getByRole("heading", { name: "桌边安静着。" })).toBeVisible();
  await expect(page.getByPlaceholder("说点场外话…")).toBeVisible();

  await openPanel(page, "主持记录");
  await expect(page.getByRole("textbox", { name: "笔记正文" })).toBeVisible();
  await openPanel(page, "GM");

  // Seed a roll and NPC line via existing APIs, wait for delivery, then end the game to verify recap.
  const rollRes = await request.post(`${API}/games/${gameId}/gm-rolls`, {
    data: { actor: "方小满", formula: "1d20+3", comparator: ">=", target: 12, reason: "察看雪痕", secret: false, client_key: "e2e-roll-1" },
  });

  expect(rollRes.ok()).toBe(true);
  await collectRollStage(page);

  const npcRes = await request.post(`${API}/games/${gameId}/npc-lines`, {
    data: { name: "店小二", speech: "这一刀，留给明夜的雪。", action: "", client_key: "e2e-npc-1" },
  });

  expect(npcRes.ok()).toBe(true);
  await expect(page.getByText("这一刀，留给明夜的雪。")).toBeVisible();

  const paginatedEventRequests: string[] = [];
  const recapRequests: string[] = [];
  const transcriptRequests: string[] = [];

  page.on("request", (req) => {
    const reqUrl = req.url();

    if (reqUrl.includes(`/games/${gameId}/events`) && reqUrl.includes("before_seq=")) {
      paginatedEventRequests.push(reqUrl);
    } else if (reqUrl.endsWith(`/games/${gameId}/recap`)) {
      recapRequests.push(reqUrl);
    } else if (reqUrl.endsWith(`/games/${gameId}/transcript`)) {
      transcriptRequests.push(reqUrl);
    }
  });

  await page.getByRole("button", { name: "结束这一局" }).click();
  await page.getByRole("button", { name: "结束这一局" }).last().click();

  const recap = page.getByRole("region", { name: "本局小结" });
  await expect(recap).toBeVisible();
  await expect(recap.getByText("这一局结束了")).toBeVisible();
  await expect(recap.getByText("店小二")).toBeVisible();
  await expect(recap.getByText("这一刀，留给明夜的雪。")).toBeVisible();
  await expect(recap.getByRole("link", { name: "再开一局" })).toBeVisible();
  await expect(page.getByTestId("dock-ended")).toContainText("1 次检定");
  expect(recapRequests.length).toBeGreaterThanOrEqual(1);
  expect(paginatedEventRequests).toEqual([]);

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    recap.getByRole("button", { name: "导出记录" }).click(),
  ]);

  expect(download.suggestedFilename()).toMatch(/\.md$/);
  const downloadedPath = await download.path();
  expect(downloadedPath).toBeTruthy();
  const downloadedText = await readFile(downloadedPath!, "utf8");
  expect(downloadedText).toContain("这一刀，留给明夜的雪。");
  expect(downloadedText).toContain("察看雪痕");

  const [dockDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("dock-ended").getByRole("button", { name: "导出记录" }).click(),
  ]);

  expect(dockDownload.suggestedFilename()).toMatch(/\.md$/);
  expect(transcriptRequests.length).toBeGreaterThanOrEqual(2);
  expect(paginatedEventRequests).toEqual([]);
  expect(errors).toEqual([]);
});

test("Responsive layouts at 1440, 1100, and 390px and reduced-motion stay clean without horizontal overflow", async ({ page }) => {
  const errors = watchErrors(page);
  await page.emulateMedia({ reducedMotion: "reduce" });

  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 1100, height: 800 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);

    for (const route of ["/", "/worlds", "/modules", "/rules", "/no-such-page"]) {
      await page.goto(route);
      await expect(page.locator("main")).toBeVisible();

      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `${route} at ${String(viewport.width)}px overflowed horizontally`).toBeLessThanOrEqual(1);
    }
  }

  expect(errors).toEqual([]);
});
