import { expect, test, type Page, type WebSocketRoute } from "@playwright/test";

async function expectClearControls(page: Page) {
  const overlaps = await page.locator(".notice").evaluateAll(notices => {
    const controls = [...document.querySelectorAll(".act-bar-actions button, .stage-dock, .agent-orb")];
    return notices.flatMap(notice => {
      const a = notice.getBoundingClientRect();
      return controls.filter(control => {
        const b = control.getBoundingClientRect();
        return b.width > 0 && b.height > 0 && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
      }).map(control => control.className);
    });
  });
  expect(overlaps).toEqual([]);
}

test("connection notices delay, replace in place, pause on focus and never move the document", async ({ page, request }, testInfo) => {
  const result = await request.post("/api/v1/samples/gray-harbor/install?fresh=true");
  const { channel_id: channelId } = await result.json() as { channel_id: string };
  const sockets: { page: WebSocketRoute; server: WebSocketRoute }[] = [];
  let hold = false;
  const pending: (() => void)[] = [];
  await page.routeWebSocket(/\/api\/v1\/ws$/, socket => {
    const server = socket.connectToServer();
    sockets.push({ page: socket, server });
    server.onMessage(raw => {
      if (hold) pending.push(() => { socket.send(raw); });
      else socket.send(raw);
    });
  });
  await page.goto(`/channels/${channelId}`);
  await expect(page.getByRole("heading", { name: "舞台", exact: true })).toBeAttached();
  await expect(page.locator(".script-paper")).toBeVisible();
  const notice = page.locator('[data-notice-key="connection"]');
  const top = await page.locator("main").evaluate(element => element.getBoundingClientRect().top);
  // The ordinary one-second reconnect must remain silent.
  await sockets[0].page.close({ code: 4000 });
  await sockets[0].server.close();
  await expect.poll(() => sockets.length).toBe(2);
  await page.waitForTimeout(1600);
  await expect(notice).toHaveCount(0);

  hold = true;
  await sockets[1].page.close({ code: 4000 });
  await sockets[1].server.close();
  await page.waitForTimeout(800);
  await expect(notice).toHaveCount(0);
  await expect(notice).toHaveText("连接中断，正在重连…×");
  await expect(notice).toHaveAttribute("role", "alert");
  expect(await page.locator("main").evaluate(element => element.getBoundingClientRect().top)).toBe(top);
  await notice.evaluate(element => { element.setAttribute("data-retained", "yes"); });
  if (testInfo.project.name === "desktop") {
    for (const [width, height] of [[1440, 900], [1100, 800], [390, 844]]) {
      await page.setViewportSize({ width, height });
      await page.screenshot({ animations: "disabled", path: testInfo.outputPath(`notice-${width}.png`) });
      const rect = await notice.boundingBox();
      expect(rect!.height).toBeLessThan(110);
      expect(rect!.x).toBeGreaterThanOrEqual(12);
      expect(rect!.x + rect!.width).toBeLessThanOrEqual(width - 12);
      await expectClearControls(page);
    }
  }
  // Focus prevents the two-second recovery message from expiring.
  await notice.getByRole("button", { name: "关闭提示" }).focus();
  hold = false;
  pending.splice(0).forEach(send => { send(); });
  await expect(notice).toContainText("已重新连接");
  await expect(notice).toHaveAttribute("role", "status");
  await expect(notice).toHaveAttribute("data-retained", "yes");
  await page.waitForTimeout(2200);
  await expect(notice).toBeVisible();
  await page.locator("#workspace").focus();
  await expect(notice).toHaveCount(0, { timeout: 3000 });
});

test("notices deduplicate, keep at most three and pause expiry while hovered", async ({ page, request, isMobile }) => {
  test.skip(isMobile, "Hover is checked with a pointer; focus and touch layout are covered above.");
  const installed = await request.post("/api/v1/samples/gray-harbor/install?fresh=true");
  const { channel_id: channelId, act_id: actId } = await installed.json() as { channel_id: string; act_id: string };
  let code = "E_VALIDATION";
  await page.route(`**/acts/${actId}/runs`, route => route.fulfill({ status: 400, json: { code } }));
  await page.goto(`/channels/${channelId}`);
  const run = page.getByRole("button", { name: /^继续推演/ });
  const notices = page.locator(".notice");
  const fail = async (next: string) => {
    code = next;
    const response = page.waitForResponse(r => r.url().endsWith(`/acts/${actId}/runs`) && r.status() === 400);
    await run.click();
    await response;
    await expect(run).toBeEnabled();
  };
  await fail(code);
  await expect(notices).toHaveCount(1);
  await fail(code);
  await expect(notices).toHaveCount(1);
  for (const next of ["E_NOT_FOUND", "E_RUN_ACTIVE", "E_BUDGET_EXCEEDED"]) await fail(next);
  await expect(notices).toHaveCount(3);
  await expect(notices.filter({ hasText: "填写的内容不合格式" })).toHaveCount(0);
  await expect(notices.last()).toHaveAttribute("role", "alert");
  await expectClearControls(page);
  // Keep the same stack when leaving the story and verify the library orb is clear.
  await page.getByRole("link", { name: "返回首页", exact: true }).click();
  await expect(page.locator(".agent-orb-root.is-floating")).toBeVisible();
  await expectClearControls(page);
  const retained = notices.filter({ hasText: "已达花费上限" });
  await retained.hover();
  await page.waitForTimeout(8300);
  await expect(notices).toHaveCount(1);
  await expect(retained).toBeVisible();
  await page.mouse.move(0, 0);
  await expect(notices).toHaveCount(0, { timeout: 9000 });
});
