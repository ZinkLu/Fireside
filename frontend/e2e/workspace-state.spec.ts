import { expect, test, type Page } from "@playwright/test";
import type { JsonObject } from "@fireside/domain";
import { API } from "./helpers";

interface WorldRef {
  id: string;
}

interface MarkdownImport {
  created: string[];
}

function selection(page: Page) {
  return page.evaluate(() => {
    const range = window.getSelection();

    return { paragraph: range?.anchorNode?.textContent, anchor: range?.anchorOffset, head: range?.focusOffset };
  });
}

test("Large workspaces load only opened files and restore their selection, scroll and tree path", async ({ page, request }) => {
  const name = `Atlas ${Date.now().toString(36)}`;
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name } })).json();
  const path = `/worlds/${world.id}`;
  const paragraphs = Array.from({ length: 90 }, (_, i) => `Paragraph ${i} in the hidden archive.`);

  const imported = await request.post(`${API}${path}/entries/markdown`, { data: { files: [
    ...Array.from({ length: 125 }, (_, i) => ({ filename: `Map ${i}.md`, text: `Unopened body ${i}` })),
    { filename: "Archives/Harbor/Logbook.md", text: paragraphs.join("\n\n") },
  ] } });

  expect(imported.ok()).toBe(true);
  const { created }: MarkdownImport = await imported.json();
  const logbook = created.at(-1)!;
  const details: string[] = [], sockets: string[] = [], bulk: string[] = [];
  page.on("request", req => {
    const pathname = new URL(req.url()).pathname;

    if (pathname === API + path + "/entities") bulk.push(pathname);
    const id = pathname.match(/\/entities\/([^/]+)$/)?.[1];

    if (id) details.push(id);
  });
  page.on("websocket", ws => {
    const id = new URL(ws.url()).pathname.match(/\/entities\/([^/]+)\/body$/)?.[1];

    if (id) sockets.push(id);
  });

  const directory = page.waitForResponse(res => res.url().endsWith(path + "/document-directory"));
  await page.goto(path);
  const rows: JsonObject[] = await (await directory).json();
  expect(rows).toHaveLength(created.length);
  expect(rows.every(row => Object.keys(row).sort().join() === "aliases,doc_type,id,name,source")).toBe(true);
  await expect(page.getByRole("heading", { name: "选择文档开始编辑" })).toBeVisible();
  expect(await page.getByRole("treeitem").count()).toBeLessThan(70);
  expect(details).toEqual([]);
  expect(sockets).toEqual([]);

  await page.keyboard.press("Control+k");
  const palette = page.getByRole("combobox", { name: "搜索文件和正文" });
  const many = page.waitForResponse(res => new URL(res.url()).pathname.endsWith("/document-search"));
  await palette.fill("unopened body");
  expect(await (await many).json()).toHaveLength(125);
  const results = page.getByRole("listbox", { name: "搜索文件和正文" });
  await expect(results.getByRole("option")).toHaveCount(100);
  await results.evaluate(el => { el.scrollTop = el.scrollHeight; });
  await expect(results.getByRole("option")).toHaveCount(125);
  await palette.fill("hidden archive");
  const hit = page.getByRole("option", { name: /Logbook/ });
  await expect(hit).toBeVisible();
  expect(details).toEqual([]);
  expect(sockets).toEqual([]);
  await hit.click();
  const main = page.getByRole("main", { name: "文档" });
  const body = main.getByRole("textbox", { name: "正文", exact: true });
  const active = page.getByRole("treeitem", { name: "Logbook" });
  await expect(active).toBeInViewport();
  await expect(active).toHaveAttribute("aria-selected", "true");
  const line = body.locator("p").nth(47);
  await line.click();
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Shift+ArrowRight");
  const saved = await selection(page);
  expect(saved).toEqual({ paragraph: paragraphs[47], anchor: 1, head: 2 });
  const scroll = await main.evaluate(el => (el.scrollTop += 120));
  expect(scroll).toBeGreaterThan(500);

  for (const revisit of ["refresh", "catalog"]) {
    if (revisit === "refresh") await page.reload();
    else {
      await page.getByRole("link", { name: "返回世界" }).click();
      await page.getByRole("link").filter({ has: page.getByRole("heading", { name, exact: true }) }).click();
    }

    await expect(page).toHaveURL(new RegExp(`doc=${logbook}$`));
    await expect(body.locator("p")).toHaveCount(paragraphs.length);
    await expect(body).toBeFocused();
    await expect.poll(() => selection(page)).toEqual(saved);
    await expect.poll(async () => Math.abs(await main.evaluate(el => el.scrollTop) - scroll)).toBeLessThanOrEqual(1);
    await expect(active).toHaveAttribute("aria-selected", "true");
    await expect(active).toBeInViewport();

    for (const folder of ["Archives", "Harbor"]) await expect(page.getByRole("treeitem", { name: folder })).toHaveAttribute("aria-expanded", "true");
  }

  // Continue from a collapsed caret after reloading without clicking the editor again.
  await page.keyboard.press("ArrowLeft");
  const caret = { ...saved, head: saved.anchor };
  await expect.poll(() => selection(page)).toEqual(caret);
  await page.reload();
  await expect(body).toBeFocused();
  await expect.poll(() => selection(page)).toEqual(caret);
  await page.keyboard.type("X");
  await expect(line).toHaveText("PXaragraph 47 in the hidden archive.");
  expect(new Set(details)).toEqual(new Set([logbook]));
  expect(new Set(sockets)).toEqual(new Set([logbook]));

  // An explicit link wins over the remembered file. A deleted bookmark never opens another body.
  const first = created[0];
  await page.goto(`${path}?doc=${first}`);
  await expect(body).toHaveText("Unopened body 0");
  expect((await request.delete(`${API}/entities/${first}`)).ok()).toBe(true);
  details.length = 0;
  sockets.length = 0;
  await page.goto(path);
  await expect(page.getByRole("heading", { name: "选择文档开始编辑" })).toBeVisible();
  expect(details).toEqual([]);
  expect(sockets).toEqual([]);
  expect(bulk).toEqual([]);
});

test("Switching files during a slow open keeps the latest document selected", async ({ page, request }) => {
  const world: WorldRef = await (await request.post(`${API}/worlds`, { data: { name: "Two maps" } })).json();
  const path = `/worlds/${world.id}`;

  const imported = await request.post(`${API}${path}/entries/markdown`, { data: { files: [
    { filename: "North.md", text: "Northern coast" }, { filename: "South.md", text: "Southern reef" },
  ] } });

  const { created: [north, south] }: MarkdownImport = await imported.json();
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route(`**/entities/${north}`, async route => { await hold; await route.continue(); });
  await page.goto(path);
  const loading = page.waitForRequest(req => req.url().endsWith(`/entities/${north}`));
  await page.getByRole("treeitem", { name: "North" }).click();
  await loading;
  const body = page.getByRole("textbox", { name: "正文", exact: true });

  try {
    await page.getByRole("treeitem", { name: "South" }).click();
    await expect(body).toHaveText("Southern reef");
  } finally { release(); }

  await page.goto(path);
  await expect(body).toHaveText("Southern reef");
  await expect(page).toHaveURL(new RegExp(`doc=${south}$`));
  await expect(page.getByRole("treeitem", { name: "South" })).toHaveAttribute("aria-selected", "true");
});
