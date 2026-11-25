import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers";

test("Authoring proposals change the document tree only after approval", async ({ page, request }) => {
  const errors = watchErrors(page);
  const world = await (await request.post("/api/v1/worlds", { data: { name: `Authoring ${Date.now().toString(36)}` } })).json() as { id: string };
  await page.goto(`/worlds/${world.id}`);
  await expect(page.getByRole("heading", { name: "还没有文档" })).toBeVisible();
  await page.getByRole("button", { name: "打开创作助手" }).click();
  await page.getByPlaceholder(/描述你想新建/).fill("Create a character document.");
  await page.getByRole("button", { name: "发送" }).click();
  const apply = page.getByRole("button", { name: /^采纳所选/ });
  await expect(apply).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("heading", { name: "还没有文档" })).toBeVisible();
  await apply.click();
  await expect(page.getByText("已采纳").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "还没有文档" })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("Assistant is hidden outside editor pages, overlays without squeezing, and follows the active document", async ({ page, request }) => {
  const errors = watchErrors(page);

  for (const route of ["/", "/worlds", "/modules", "/rules", "/settings"]) {
    await page.goto(route);
    await expect(page.getByRole("button", { name: "打开创作助手" })).toHaveCount(0);
  }

  await page.goto("/");
  await page.keyboard.press("Control+Shift+K");
  await expect(page.getByRole("complementary", { name: "创作助手" })).toHaveCount(0);

  const stamp = Date.now().toString(36);
  const world = await (await request.post("/api/v1/worlds", { data: { name: `Context ${stamp}` } })).json() as { id: string };
  const firstDoc = "雾港码头";
  const secondDoc = "阿澈";
  expect((await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: firstDoc, doc_type: "text" } })).ok()).toBe(true);
  expect((await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: secondDoc, doc_type: "character" } })).ok()).toBe(true);

  await page.goto(`/worlds/${world.id}`);
  await expect(page.getByRole("heading", { name: "选择文档开始编辑" })).toBeVisible();
  const panel = page.getByRole("complementary", { name: "创作助手" });
  await page.getByRole("button", { name: "打开创作助手" }).click();
  await expect(panel.getByLabel("当前工作区").getByText("整个工作区", { exact: true })).toBeVisible();

  const tree = page.getByRole("tree", { name: "世界文件" });
  await tree.getByRole("treeitem", { name: firstDoc, exact: true }).click();
  const titleInput = page.getByRole("textbox", { name: "标题" });
  await expect(titleInput).toHaveValue(firstDoc);
  await panel.getByRole("button", { name: "收起创作助手" }).click();

  const editorMain = page.getByRole("main", { name: "文档" });
  const body = editorMain.getByRole("textbox", { name: "正文", exact: true });
  await expect(body).toBeVisible();
  await body.focus();
  await page.keyboard.press("Control+Shift+k");
  await expect(page.getByRole("textbox", { name: "向创作助手提问" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(body).toBeFocused();
  const beforeMain = await editorMain.boundingBox();
  const beforeBody = await body.boundingBox();

  await page.getByRole("button", { name: "打开创作助手" }).click();
  await expect(panel).toBeVisible();
  expect(await editorMain.boundingBox()).toEqual(beforeMain);
  expect(await body.boundingBox()).toEqual(beforeBody);

  await expect(panel.getByLabel("创作范围")).toHaveCount(0);
  await expect(panel.getByText(firstDoc, { exact: true }).first()).toBeVisible();
  await expect(panel.getByText("当前文档", { exact: true })).toBeVisible();

  await panel.getByPlaceholder(/描述你想新建/).fill("Expand the current document.");
  await panel.getByRole("button", { name: "发送" }).click();
  await expect(panel.getByText(`Review the proposed addition to ${firstDoc}.`)).toBeVisible({ timeout: 20_000 });
  await expect(panel.getByText(`· ${firstDoc}`)).toBeVisible();

  // Switching documents in the tree updates assistant context automatically while overlay stays open.
  const row = tree.getByRole("treeitem", { name: secondDoc, exact: true });
  await row.click();
  await expect(titleInput).toHaveValue(secondDoc);
  await expect(panel.getByLabel("当前工作区").getByText(secondDoc, { exact: true })).toBeVisible();

  await panel.getByPlaceholder(/描述你想新建/).fill("Expand this other document.");
  await panel.getByRole("button", { name: "发送" }).click();
  await expect(panel.getByText(`Review the proposed addition to ${secondDoc}.`)).toBeVisible({ timeout: 20_000 });
  await expect(panel.getByText(`· ${secondDoc}`)).toBeVisible();

  await row.focus();
  await panel.getByRole("textbox", { name: "向创作助手提问" }).focus();
  await page.keyboard.press("Escape");
  await expect(row).toBeFocused();
  await page.keyboard.press("Control+Shift+k");
  await expect(panel).toBeVisible();
  await row.press("Escape");
  await expect(panel).toHaveCount(0);
  await expect(row).toBeFocused();
  expect(errors).toEqual([]);
});

test("Strict strategy shows conflict banner on concurrent edits while merge strategy merges disjoint edits cleanly", async ({ page, request }) => {
  const errors = watchErrors(page);

  try {
    expect((await request.post("/__test/control", { data: { authoring_context_strategy: "progressive", authoring_apply_strategy: "strict" } })).ok()).toBe(true);
    const stamp = Date.now().toString(36);
    const world = await (await request.post("/api/v1/worlds", { data: { name: `StrictMerge ${stamp}` } })).json() as { id: string };
    const docA = await (await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: "灯塔", doc_type: "text" } })).json() as { id: string };
    const docB = await (await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: "哨岗", doc_type: "text" } })).json() as { id: string };

    await page.goto(`/worlds/${world.id}?doc=${docA.id}`);
    const body = page.getByRole("main", { name: "文档" }).getByRole("textbox", { name: "正文", exact: true });
    await expect(body).toBeVisible();
    await body.click();
    await page.keyboard.type("First paragraph about the old lamp.");
    await page.keyboard.press("Enter");
    await page.keyboard.type("Second paragraph about the harbor.");
    await expect.poll(async () => ((await (await request.get(`/api/v1/entities/${docA.id}`)).json()) as { body_markdown: string }).body_markdown).toContain("Second paragraph");

    // Generate a progressive proposal on docA.
    const panel = page.getByRole("complementary", { name: "创作助手" });
    await page.getByRole("button", { name: "打开创作助手" }).click();
    await panel.getByPlaceholder(/描述你想新建/).fill("Expand the lighthouse notes.");
    await panel.getByRole("button", { name: "发送" }).click();
    const applyBtn = panel.getByRole("button", { name: /^采纳所选/ });
    await expect(applyBtn).toBeVisible({ timeout: 20_000 });

    // Concurrently modify docB (different document).
    expect((await request.patch(`/api/v1/entities/${docB.id}`, { data: { summary: "Author updated watchpost." } })).ok()).toBe(true);

    // Under strict strategy, applying returns 409 and shows the existing conflict banner.
    await applyBtn.click();
    await expect(panel.getByText("目标资料或提案已发生变化，本次没有写入")).toBeVisible();
    await expect(panel.getByRole("button", { name: "重新生成提案" })).toBeVisible();

    // Switch to merge strategy, reload proposal state, and concurrently edit docA's first paragraph in the live editor!
    expect((await request.post("/__test/control", { data: { authoring_context_strategy: "progressive", authoring_apply_strategy: "merge" } })).ok()).toBe(true);
    await panel.getByRole("button", { name: "加载最新提案" }).click();
    await expect(applyBtn).toBeEnabled();

    await body.click();
    await page.keyboard.press("Home");
    await page.keyboard.type("Author note: ");
    await expect.poll(async () => ((await (await request.get(`/api/v1/entities/${docA.id}`)).json()) as { body_markdown: string }).body_markdown).toContain("Author note:");

    // Under merge strategy, disjoint edits merge cleanly without conflict!
    await applyBtn.click();
    await expect(panel.getByText("已采纳").first()).toBeVisible();
    const afterDocA = await (await request.get(`/api/v1/entities/${docA.id}`)).json() as { body_markdown: string };
    expect(afterDocA.body_markdown).toContain("Author note:");
    expect(afterDocA.body_markdown).toContain("Local residents remember the incident.");
    // Only the intentional strict-mode 409 conflict should appear in HTTP error watch logs.
    expect(errors.filter((entry) => !entry.startsWith("409 POST "))).toEqual([]);
    expect(errors.some((entry) => entry.startsWith("409 POST "))).toBe(true);
  } finally {
    await request.post("/__test/control", { data: {} });
  }
});

test("Merge strategy shows three-way conflict review UI for same-paragraph edits and resolves via manual edit", async ({ page, request }) => {
  const errors = watchErrors(page);

  try {
    expect((await request.post("/__test/control", { data: { authoring_context_strategy: "progressive", authoring_apply_strategy: "merge" } })).ok()).toBe(true);
    const stamp = Date.now().toString(36);
    const world = await (await request.post("/api/v1/worlds", { data: { name: `ConflictUI ${stamp}` } })).json() as { id: string };
    const doc = await (await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: "钟楼", doc_type: "text" } })).json() as { id: string };

    await page.goto(`/worlds/${world.id}?doc=${doc.id}`);
    const body = page.getByRole("main", { name: "文档" }).getByRole("textbox", { name: "正文", exact: true });
    await expect(body).toBeVisible();
    await body.click();
    await page.keyboard.type("Old bronze bell rings at dusk.");
    await expect.poll(async () => ((await (await request.get(`/api/v1/entities/${doc.id}`)).json()) as { body_markdown: string }).body_markdown).toContain("Old bronze bell");

    // Generate progressive proposal via assistant UI.
    const panel = page.getByRole("complementary", { name: "创作助手" });
    await page.getByRole("button", { name: "打开创作助手" }).click();
    await panel.getByPlaceholder(/描述你想新建/).fill("Revise the bell description.");
    await panel.getByRole("button", { name: "发送" }).click();
    const applyBtn = panel.getByRole("button", { name: /^采纳所选/ });
    await expect(applyBtn).toBeVisible({ timeout: 20_000 });

    // Edit the pending proposal in the UI so it modifies the SAME first paragraph (recomputing Loro delta from body_base).
    await panel.getByRole("button", { name: "编辑提案" }).click();
    const dialog = page.getByRole("dialog", { name: "编辑变更提案" });
    const propBody = dialog.getByRole("textbox", { name: "提案正文", exact: true });
    await expect(propBody).toBeVisible();
    await propBody.click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("Silver enchanted bell rings at dusk.");
    await dialog.getByRole("button", { name: "保存提案" }).click();
    await expect(dialog).toHaveCount(0);

    // Concurrently edit the SAME paragraph in the live document editor!
    await body.click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("Cracked iron bell rings at dusk.");
    await expect.poll(async () => ((await (await request.get(`/api/v1/entities/${doc.id}`)).json()) as { body_markdown: string }).body_markdown).toContain("Cracked iron bell");

    // Click Apply -> triggers three-way conflict review UI without overwriting live document!
    await applyBtn.click();

    // Three-way conflict review region appears with Base, Ours (proposal), and Theirs (live document)!
    const conflictRegion = panel.getByRole("region", { name: "冲突复核" });
    await expect(conflictRegion).toBeVisible();
    await expect(conflictRegion.getByText("基准版本")).toBeVisible();
    await expect(conflictRegion.getByText("Old bronze bell rings at dusk.")).toBeVisible();
    await expect(conflictRegion.getByText("提案版本")).toBeVisible();
    await expect(conflictRegion.getByText("Silver enchanted bell rings at dusk.")).toBeVisible();
    await expect(conflictRegion.getByText("当前文档")).toBeVisible();
    await expect(conflictRegion.getByText("Cracked iron bell rings at dusk.")).toBeVisible();

    // Live document must remain untouched (no silent interleaving).
    const beforeResolve = await (await request.get(`/api/v1/entities/${doc.id}`)).json() as { body_markdown: string };
    expect(beforeResolve.body_markdown).toContain("Cracked iron bell");
    expect(beforeResolve.body_markdown).not.toContain("Silver enchanted");

    // Choose "手动编辑后采纳", edit the combined prose, and confirm apply!
    const confirmBtn = panel.getByRole("button", { name: "确认冲突处理并采纳" });
    await expect(confirmBtn).toBeDisabled();
    await conflictRegion.getByRole("button", { name: "手动编辑后采纳" }).click();
    await expect(confirmBtn).toBeEnabled();
    const manualEditor = conflictRegion.getByRole("textbox", { name: "手动编辑正文", exact: true });
    await expect(manualEditor).toBeVisible();
    await manualEditor.click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("Cracked silver bell rings at dusk.");
    await confirmBtn.click();

    await expect(panel.getByText("已采纳").first()).toBeVisible();
    await expect(conflictRegion).toHaveCount(0);
    const afterResolve = await (await request.get(`/api/v1/entities/${doc.id}`)).json() as { body_markdown: string };
    expect(afterResolve.body_markdown).toBe("Cracked silver bell rings at dusk.");

    // Second conflict in the same session: choose "保留现版" -> keeps live document intact and marks operation skipped.
    await panel.getByPlaceholder(/描述你想新建/).fill("Another bell revision.");
    await panel.getByRole("button", { name: "发送" }).click();
    const secondApply = panel.getByRole("button", { name: /^采纳所选/ });
    await expect(secondApply).toBeVisible({ timeout: 20_000 });
    await panel.getByRole("button", { name: "编辑提案" }).last().click();
    const dialog2 = page.getByRole("dialog", { name: "编辑变更提案" });
    const propBody2 = dialog2.getByRole("textbox", { name: "提案正文", exact: true });
    await propBody2.click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("Golden bell rings at dusk.");
    await dialog2.getByRole("button", { name: "保存提案" }).click();
    await expect(dialog2).toHaveCount(0);

    await body.click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("Weathered steel bell rings at dusk.");
    await expect.poll(async () => ((await (await request.get(`/api/v1/entities/${doc.id}`)).json()) as { body_markdown: string }).body_markdown).toContain("Weathered steel bell");

    await secondApply.click();
    await expect(conflictRegion).toBeVisible();
    await conflictRegion.getByRole("button", { name: "保留现版" }).click();
    await panel.getByRole("button", { name: "确认冲突处理并采纳" }).click();
    await expect(panel.getByText("已略过").first()).toBeVisible();
    const kept = await (await request.get(`/api/v1/entities/${doc.id}`)).json() as { body_markdown: string };
    expect(kept.body_markdown).toBe("Weathered steel bell rings at dusk.");
    expect(errors).toEqual([]);
  } finally {
    await request.post("/__test/control", { data: {} });
  }
});

test("Merge strategy use_proposal resolution preserves concurrent edits in non-conflicting paragraphs", async ({ page, request }) => {
  const errors = watchErrors(page);

  try {
    expect((await request.post("/__test/control", { data: { authoring_context_strategy: "progressive", authoring_apply_strategy: "merge" } })).ok()).toBe(true);
    const stamp = Date.now().toString(36);
    const world = await (await request.post("/api/v1/worlds", { data: { name: `UseProposalMerge ${stamp}` } })).json() as { id: string };
    const doc = await (await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: "观星塔", doc_type: "text" } })).json() as { id: string };

    await page.goto(`/worlds/${world.id}?doc=${doc.id}`);
    const body = page.getByRole("main", { name: "文档" }).getByRole("textbox", { name: "正文", exact: true });
    await expect(body).toBeVisible();
    await body.click();
    await page.keyboard.type("First paragraph about harbor maps.");
    await page.keyboard.press("Enter");
    await page.keyboard.type("Second paragraph about bronze bells.");
    await expect.poll(async () => ((await (await request.get(`/api/v1/entities/${doc.id}`)).json()) as { body_markdown: string }).body_markdown).toContain("bronze bells");

    const panel = page.getByRole("complementary", { name: "创作助手" });
    await page.getByRole("button", { name: "打开创作助手" }).click();
    await panel.getByPlaceholder(/描述你想新建/).fill("Revise the second paragraph.");
    await panel.getByRole("button", { name: "发送" }).click();
    const applyBtn = panel.getByRole("button", { name: /^采纳所选/ });
    await expect(applyBtn).toBeVisible({ timeout: 20_000 });

    // Edit proposal in UI so ONLY the second paragraph changes (first paragraph stays identical to base).
    await panel.getByRole("button", { name: "编辑提案" }).click();
    const dialog = page.getByRole("dialog", { name: "编辑变更提案" });
    const propBody = dialog.getByRole("textbox", { name: "提案正文", exact: true });
    await expect(propBody).toBeVisible();
    await propBody.click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("First paragraph about harbor maps.");
    await page.keyboard.press("Enter");
    await page.keyboard.type("Second paragraph about silver bells.");
    await dialog.getByRole("button", { name: "保存提案" }).click();
    await expect(dialog).toHaveCount(0);

    // Concurrently edit BOTH paragraphs in the live editor (Para 1 non-conflicting, Para 2 conflicting).
    await body.click();
    await page.keyboard.press("ControlOrMeta+a");
    await page.keyboard.type("First paragraph about celestial maps.");
    await page.keyboard.press("Enter");
    await page.keyboard.type("Second paragraph about iron bells.");
    await expect.poll(async () => ((await (await request.get(`/api/v1/entities/${doc.id}`)).json()) as { body_markdown: string }).body_markdown).toContain("iron bells");

    // Click Apply -> triggers three-way conflict review; choose "采用提案版" and confirm.
    await applyBtn.click();
    const conflictRegion = panel.getByRole("region", { name: "冲突复核" });
    await expect(conflictRegion).toBeVisible();
    await conflictRegion.getByRole("button", { name: "采用提案版" }).click();
    await panel.getByRole("button", { name: "确认冲突处理并采纳" }).click();
    await expect(panel.getByText("已采纳").first()).toBeVisible();
    await expect(conflictRegion).toHaveCount(0);

    // Non-conflicting human edit in Para 1 MUST survive, while conflicting Para 2 takes proposal version!
    const finalDoc = await (await request.get(`/api/v1/entities/${doc.id}`)).json() as { body_markdown: string };
    expect(finalDoc.body_markdown).toContain("First paragraph about celestial maps.");
    expect(finalDoc.body_markdown).toContain("Second paragraph about silver bells.");
    expect(finalDoc.body_markdown).not.toContain("iron bells");
    expect(errors).toEqual([]);
  } finally {
    await request.post("/__test/control", { data: {} });
  }
});

test("Static strategy override generates and applies proposals without regression", async ({ page, request }) => {
  const errors = watchErrors(page);

  try {
    expect((await request.post("/__test/control", { data: { authoring_context_strategy: "static", authoring_apply_strategy: "strict" } })).ok()).toBe(true);
    const stamp = Date.now().toString(36);
    const world = await (await request.post("/api/v1/worlds", { data: { name: `StaticOverride ${stamp}` } })).json() as { id: string };
    const doc = await (await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: "旧港灯塔", doc_type: "text" } })).json() as { id: string };

    await page.goto(`/worlds/${world.id}?doc=${doc.id}`);
    const body = page.getByRole("main", { name: "文档" }).getByRole("textbox", { name: "正文", exact: true });
    await expect(body).toBeVisible();
    await body.click();
    await page.keyboard.type("The static lantern shines through fog.");
    await expect.poll(async () => ((await (await request.get(`/api/v1/entities/${doc.id}`)).json()) as { body_markdown: string }).body_markdown).toContain("static lantern");

    const panel = page.getByRole("complementary", { name: "创作助手" });
    await page.getByRole("button", { name: "打开创作助手" }).click();
    await panel.getByPlaceholder(/描述你想新建/).fill("Expand the lantern entry.");
    await panel.getByRole("button", { name: "发送" }).click();
    const applyBtn = panel.getByRole("button", { name: /^采纳所选/ });
    await expect(applyBtn).toBeVisible({ timeout: 20_000 });
    await applyBtn.click();
    await expect(panel.getByText("已采纳").first()).toBeVisible();

    const updated = await (await request.get(`/api/v1/entities/${doc.id}`)).json() as { body_markdown: string };
    expect(updated.body_markdown).toContain("The static lantern shines through fog.");
    expect(updated.body_markdown).toContain("Local residents remember the incident.");
    expect(errors).toEqual([]);
  } finally {
    await request.post("/__test/control", { data: {} });
  }
});

test("Default progressive strategy shows localized Chinese status frames and applies a targeted proposal on SRD 1,169-doc world", async ({ page, request }) => {
  const errors = watchErrors(page);

  try {
    expect((await request.post("/api/v1/play/samples/sunken-belfry")).ok()).toBe(true);
    const worlds = await (await request.get("/api/v1/worlds")).json() as { id: string; rules: string }[];
    const srd = worlds.find((w) => w.rules === "dnd5e_srd")!;
    const directory = await (await request.get(`/api/v1/worlds/${srd.id}/document-directory`)).json() as { id: string; name: string }[];
    expect(directory.length).toBe(1169);
    const sage = directory.find((d) => d.name === "Sage")!;

    // Keep default progressive + strict strategy; add mild latency so streaming status frames stay observable.
    expect((await request.post("/__test/control", { data: { latency_ms: 350 } })).ok()).toBe(true);
    await page.goto(`/worlds/${srd.id}?doc=${sage.id}`);
    await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue("Sage");

    const panel = page.getByRole("complementary", { name: "创作助手" });
    await page.getByRole("button", { name: "打开创作助手" }).click();
    await panel.getByPlaceholder(/描述你想新建/).fill("Expand the Sage background.");
    await panel.getByRole("button", { name: "发送" }).click();

    const status = panel.getByRole("status");
    await expect(status).toContainText(/正在(?:读取工作区|阅读《Sage》|修改《Sage》|整理回复|保存回复|连接创作助手)/, { timeout: 10_000 });
    await expect(status).not.toContainText(/Editing document|Reading document|Reading workspace/);

    const applyBtn = panel.getByRole("button", { name: /^采纳所选/ });
    await expect(applyBtn).toBeVisible({ timeout: 25_000 });
    await applyBtn.click();
    await expect(panel.getByText("已采纳").first()).toBeVisible();

    const updated = await (await request.get(`/api/v1/entities/${sage.id}`)).json() as { body_markdown: string };
    expect(updated.body_markdown).toContain("Local residents remember the incident.");
    expect(errors).toEqual([]);
  } finally {
    await request.post("/__test/control", { data: {} });
  }
});

test("Reloading mid-reply preserves localized status with document name across reconnect", async ({ page, request }) => {
  const errors = watchErrors(page);

  try {
    const stamp = Date.now().toString(36);
    const world = await (await request.post("/api/v1/worlds", { data: { name: `ReconnectDoc ${stamp}` } })).json() as { id: string };
    const doc = await (await request.post(`/api/v1/worlds/${world.id}/entities`, { data: { name: "星盘阁", doc_type: "text" } })).json() as { id: string };

    // Add enough latency so the reply remains in-flight across a full page reload after reading/editing the document.
    expect((await request.post("/__test/control", { data: { latency_ms: 2500, authoring_context_strategy: "progressive", authoring_apply_strategy: "strict" } })).ok()).toBe(true);
    await page.goto(`/worlds/${world.id}?doc=${doc.id}`);
    await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue("星盘阁");

    const panel = page.getByRole("complementary", { name: "创作助手" });
    await page.getByRole("button", { name: "打开创作助手" }).click();
    await panel.getByPlaceholder(/描述你想新建/).fill("Expand the observatory entry.");
    await panel.getByRole("button", { name: "发送" }).click();

    // Wait until a document-scoped status with 《星盘阁》 is active on the server.
    const status = panel.locator(".authoring-stream-status");
    await expect(status).toContainText(/正在(?:阅读|修改)《星盘阁》…/, { timeout: 15_000 });

    // Reload the page mid-reply and reopen the assistant once workspace host is mounted.
    await page.reload();
    await expect(page.getByRole("textbox", { name: "标题" })).toHaveValue("星盘阁");
    await page.getByRole("button", { name: "打开创作助手" }).click();
    const reconnectedPanel = page.getByRole("complementary", { name: "创作助手" });
    await expect(reconnectedPanel.locator(".authoring-stream-status")).toContainText(/正在(?:阅读|修改)《星盘阁》…/, { timeout: 10_000 });

    // Reply completes cleanly after reattaching.
    const applyBtn = reconnectedPanel.getByRole("button", { name: /^采纳所选/ });
    await expect(applyBtn).toBeVisible({ timeout: 25_000 });
    expect(errors).toEqual([]);
  } finally {
    await request.post("/__test/control", { data: {} });
  }
});
