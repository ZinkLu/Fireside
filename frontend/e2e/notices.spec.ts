import { expect, test, type WebSocketRoute } from "@playwright/test";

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
