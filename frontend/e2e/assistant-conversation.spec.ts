import { expect, test, type APIRequestContext, type Page, type WebSocketRoute } from "@playwright/test";
import type { AuthoringDetail, AuthoringMessage, AuthoringSession } from "../packages/web/src/features/authoring/types";

const API = "/api/v1";
const prompt = "请整理北港的设定，并指出需要补充的内容。";
const reply = "# 资料整理\n\n**重点**：北港位于内海。\n\n- 港口终年有雾。\n- 灯塔在夜间开放。\n\n> 仍需核对灯塔的历史。\n\n| 地点 | 状态 |\n| --- | --- |\n| 灯塔 | 待核对 |";

/** The page's realtime connection with authoring replies answered by the test instead of a model. */
interface ReplyHarness {
  socket?: WebSocketRoute;
  authoringSub?: string;
  authoringSubscribes: number;
  sends: { reply_id: string; session_id: string }[];
}

async function conversation(page: Page, request: APIRequestContext, content?: string) {
  const response = await request.post(`${API}/worlds`, { data: { name: "助手交互回归世界" } });
  expect(response.status()).toBe(201);
  const world = await response.json() as { id: string };
  const created = await request.post(`${API}/worlds/${world.id}/authoring/sessions`, {
    data: { title: "北港的设定与人物关系", loop: "pydantic_ai" },
  });
  expect(created.ok()).toBeTruthy();
  const session = await created.json() as AuthoringSession;
  const detail: AuthoringDetail = { session, messages: [], proposals: [] };
  const message = (role: "user" | "assistant", value: string): AuthoringMessage => ({
    id: `ams_browser_${role}`, session_id: session.id, role, content: value,
    citations: [], created_at: session.created_at,
  });
  if (content) detail.messages = [message("user", prompt), message("assistant", content)];
  await page.route(`**${API}/authoring/sessions/${session.id}`, (route) => route.fulfill({ json: detail }));
  return {
    world, session, detail, message,
    open: () => page.goto(`/assistant?world=${world.id}&session=${session.id}`),
  };
}

/** Answer authoring.send ourselves so an eventual complete reply cannot pass a streaming assertion; everything else reaches the server. */
async function installReplies(page: Page): Promise<ReplyHarness> {
  const harness: ReplyHarness = { sends: [], authoringSubscribes: 0 };
  await page.routeWebSocket(/\/api\/v1\/ws$/, (ws) => {
    const server = ws.connectToServer();
    harness.socket = ws;
    ws.onMessage((raw) => {
      const message = JSON.parse(String(raw)) as { type: string; sub?: string; topic?: { kind: string }; reply_id?: string; session_id?: string; message?: { content: string } };
      if (message.type === "authoring.send" && message.reply_id && message.session_id) {
        harness.sends.push({ reply_id: message.reply_id, session_id: message.session_id });
        ws.send(JSON.stringify({ type: "accepted", reply_id: message.reply_id, reply: {
          reply_id: message.reply_id, status: "running", content: message.message?.content ?? "", status_message: "", answer: "", started_at: new Date().toISOString(),
        } }));
        return;
      }
      if (message.type === "subscribe" && message.topic?.kind === "authoring") {
        harness.authoringSub = message.sub;
        harness.authoringSubscribes += 1;
      }
      server.send(raw);
    });
    // The server knows nothing about the test's replies: drop its snapshots of the authoring topic.
    server.onMessage((raw) => {
      const message = JSON.parse(String(raw)) as { type: string; event?: string };
      if (message.type === "event" && message.event === "reply.snapshot") return;
      ws.send(raw);
    });
  });
  return harness;
}

let frameSeq = 0;
function emit(harness: ReplyHarness, event: "status" | "answer" | "complete" | "error", payload: unknown) {
  const sent = harness.sends.at(-1);
  if (!harness.socket || !harness.authoringSub || !sent) throw new Error("The assistant has not sent its message");
  frameSeq += 1;
  harness.socket.send(JSON.stringify({
    type: "event", sub: harness.authoringSub, event: `reply.${event}`,
    ...(event === "answer" ? {} : { id: `frm_test_${String(frameSeq)}` }),
    data: { session_id: sent.session_id, reply_id: sent.reply_id, payload },
  }));
}

test("Assistant history is compact and aligned; replies have readable Markdown and a visible composer", async ({ page, request, isMobile }, testInfo) => {
  const fixture = await conversation(page, request, reply);
  for (const title of ["灯塔与失踪的守塔人", "检查人物之间的关系"]) {
    const response = await request.post(`${API}/worlds/${fixture.world.id}/authoring/sessions`, { data: { title } });
    expect(response.ok()).toBeTruthy();
  }
  await fixture.open();
  const assistant = page.locator(".authoring-message.is-assistant");
  await expect(assistant.getByRole("heading", { name: "资料整理" })).toBeVisible();
  await expect(assistant.locator("strong")).toHaveText("重点");
  await expect(assistant.getByRole("listitem")).toHaveCount(2);
  await expect(assistant.locator("blockquote")).toContainText("仍需核对");
  await expect(assistant.getByRole("columnheader", { name: "地点" })).toBeVisible();
  const headingSize = await assistant.getByRole("heading").evaluate((node) => Number.parseFloat(getComputedStyle(node).fontSize));
  const bodySize = await assistant.locator("p").first().evaluate((node) => Number.parseFloat(getComputedStyle(node).fontSize));
  expect(headingSize).toBeGreaterThan(bodySize);
  if (!isMobile) {
    const rows = page.getByRole("navigation", { name: "创作助手历史会话" }).getByRole("button");
    await expect(rows).toHaveCount(3);
    for (const row of await rows.all()) {
      const layout = await row.evaluate((node) => {
        const box = node.getBoundingClientRect();
        const first = node.querySelector("span")?.getBoundingClientRect();
        return { height: box.height, leftInset: first ? first.left - box.left : Infinity };
      });
      expect(layout.height).toBeLessThanOrEqual(76);
      expect(layout.leftInset).toBeLessThanOrEqual(18);
      expect(layout.leftInset).toBeGreaterThanOrEqual(0);
    }
  } else {
    await expect(page.getByRole("combobox", { name: "历史会话" })).toBeVisible();
  }
  const send = page.getByRole("button", { name: "发送", exact: true });
  await expect(send).toBeVisible();
  const box = await send.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.y + box!.height).toBeLessThanOrEqual(page.viewportSize()!.height);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
  await page.screenshot({ path: testInfo.outputPath("assistant-conversation.png"), fullPage: true });
});

test("Web research stays optional and requires its own search keywords", async ({ page, request }) => {
  const fixture = await conversation(page, request);
  await page.route(`**${API}/authoring/capabilities`, (route) => route.fulfill({
    json: { web_search: { provider: "wikipedia", available: true, label: "Wikipedia" } },
  }));
  await fixture.open();
  await page.getByRole("textbox", { name: "向创作助手提问" }).fill(prompt);
  const send = page.getByRole("button", { name: "发送", exact: true });
  await expect(send).toBeEnabled();
  await expect(page.getByRole("textbox", { name: "搜索关键词" })).toBeHidden();
  const research = page.getByRole("button", { name: "联网补充", exact: true });
  await expect(research).toHaveAttribute("aria-pressed", "false");
  await research.click();
  await expect(research).toHaveAttribute("aria-pressed", "true");
  const keywords = page.getByRole("textbox", { name: "搜索关键词" });
  await expect(keywords).toBeVisible();
  await expect(send).toBeDisabled();
  await keywords.fill("港口灯塔 历史");
  await expect(send).toBeEnabled();
  await expect(page.getByText(/只发送关键词，不上传原文或会话/)).toBeVisible();
  await research.click();
  await expect(research).toHaveAttribute("aria-pressed", "false");
  await expect(keywords).toBeHidden();
  await expect(send).toBeEnabled();
});

test("The assistant drawer keeps expanded controls reachable in a short viewport", async ({ page, request, isMobile }, testInfo) => {
  await page.setViewportSize({ width: isMobile ? 390 : 1280, height: isMobile ? 400 : 360 });
  const fixture = await conversation(page, request);
  await page.route(`**${API}/authoring/capabilities`, (route) => route.fulfill({
    json: { web_search: { provider: "wikipedia", available: true, label: "Wikipedia" } },
  }));
  await fixture.open();
  await page.getByRole("button", { name: "在侧栏打开", exact: true }).click();
  const drawer = page.getByRole("dialog", { name: "创作助手", exact: true });
  await drawer.getByRole("button", { name: "引擎详情", exact: true }).click();
  const input = drawer.getByRole("textbox", { name: "向创作助手提问" });
  await input.fill(prompt);
  await drawer.getByRole("button", { name: "联网补充", exact: true }).click();
  const keywords = drawer.getByRole("textbox", { name: "搜索关键词" });
  await keywords.focus();
  // Native focus scrolling can leave a fractional border pixel outside the scrollport.
  await expect(keywords).toBeInViewport({ ratio: 0.99 });
  await keywords.fill("港口灯塔 历史");
  const send = drawer.getByRole("button", { name: "发送", exact: true });
  await send.focus();
  await expect(send).toBeInViewport({ ratio: 0.99 });
  await expect(send).toBeEnabled();
  await page.screenshot({ path: testInfo.outputPath("assistant-short-drawer.png") });
});

test("Assistant renders answer snapshots before completion and keeps following when moving to the drawer", async ({ page, request }, testInfo) => {
  const fixture = await conversation(page, request);
  const replies = await installReplies(page);
  await fixture.open();
  await page.getByRole("textbox", { name: "向创作助手提问" }).fill(prompt);
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect.poll(() => replies.sends.length).toBe(1);
  emit(replies, "status", { message: "正在查阅世界资料…" });
  await expect(page.getByRole("log", { name: "创作助手会话" })).toHaveAttribute("aria-busy", "true");
  emit(replies, "answer", { content: "# 资料整理\n\n先确认北港的位置。" });
  await expect(page.locator(".authoring-message.is-assistant")).toContainText("先确认北港的位置。");
  await expect(page.getByRole("textbox", { name: "向创作助手提问" })).toBeDisabled();
  await page.getByRole("button", { name: "在侧栏打开", exact: true }).click();
  const drawer = page.getByRole("dialog", { name: "创作助手", exact: true });
  await expect(drawer).toBeVisible();
  await expect(drawer.locator(".authoring-message.is-assistant")).toContainText("先确认北港的位置。");
  emit(replies, "answer", { content: "# 资料整理\n\n先确认北港的位置。\n\n再补充灯塔的历史。" });
  await expect(drawer.locator(".authoring-message.is-assistant")).toContainText("再补充灯塔的历史。");
  await expect(drawer.getByRole("log")).toHaveAttribute("aria-busy", "true");
  await page.screenshot({ path: testInfo.outputPath("assistant-streaming.png"), fullPage: true });
  await drawer.getByRole("button", { name: "打开完整对话页" }).click();
  await expect(page.getByRole("log")).toHaveAttribute("aria-busy", "true");
  const longReply = `${reply}\n\n${Array.from({ length: 40 }, (_, i) => `第 ${String(i + 1)} 条补充资料：港口的每个细节都需要查阅原始设定。`).join("\n\n")}`;
  emit(replies, "answer", { content: longReply });
  const log = page.getByRole("log");
  await expect.poll(() => log.evaluate((node) => node.scrollTop)).toBeGreaterThan(0);
  await log.evaluate((node) => { node.scrollTop = 0; });
  await expect(page.getByRole("button", { name: "查看最新回复" })).toBeVisible();
  fixture.detail.messages = [fixture.message("user", prompt), fixture.message("assistant", longReply)];
  emit(replies, "complete", { session: fixture.session, message: fixture.detail.messages[1], proposal: null });
  await expect(page.getByRole("log")).toHaveAttribute("aria-busy", "false");
  await expect.poll(() => log.evaluate((node) => node.scrollTop)).toBe(0);
  await expect(page.getByRole("button", { name: "查看最新回复" })).toBeVisible();
  await expect(page.locator(".authoring-message.is-user")).toHaveCount(1);
  await expect(page.locator(".authoring-message.is-assistant")).toHaveCount(1);
  await expect(page.locator(".authoring-message.is-assistant").getByRole("heading", { name: "资料整理" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "向创作助手提问" })).toHaveValue("");
});

test("A failed reply keeps the draft and a retry replaces the unfinished answer", async ({ page, request }) => {
  const fixture = await conversation(page, request);
  const replies = await installReplies(page);
  await fixture.open();
  const input = page.getByRole("textbox", { name: "向创作助手提问" });
  await input.fill(prompt);
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect.poll(() => replies.sends.length).toBe(1);
  emit(replies, "answer", { content: "这段回复尚未完成" });
  await expect(page.locator(".authoring-message.is-assistant")).toContainText("这段回复尚未完成");
  emit(replies, "error", { code: "E_PROVIDER_UNAVAILABLE", detail: "测试连接中断，请重试。" });
  await expect(page.getByRole("log")).toHaveAttribute("aria-busy", "false");
  await expect(input).toHaveValue(prompt);
  await expect(input).toBeEnabled();
  await page.getByRole("button", { name: "重试", exact: true }).click();
  await expect.poll(() => replies.sends.length).toBe(2);
  expect(replies.sends[1].reply_id).not.toBe(replies.sends[0].reply_id);
  emit(replies, "answer", { content: "重新生成的完整回复。" });
  await expect(page.locator(".authoring-message.is-assistant")).toContainText("重新生成的完整回复。");
  await expect(page.getByRole("log")).not.toContainText("这段回复尚未完成");
  fixture.detail.messages = [fixture.message("user", prompt), fixture.message("assistant", "重新生成的完整回复。")];
  emit(replies, "complete", { session: fixture.session, message: fixture.detail.messages[1], proposal: null });
  await expect(input).toHaveValue("");
  await expect(page.locator(".authoring-message.is-user")).toHaveCount(1);
  await expect(page.locator(".authoring-message.is-assistant")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "重试", exact: true })).toHaveCount(0);
});

test("Reloading while a reply is generating follows the same reply; a reply lost to a restart returns the draft", async ({ page, request }) => {
  const fixture = await conversation(page, request);
  const replies = await installReplies(page);
  await fixture.open();
  const input = page.getByRole("textbox", { name: "向创作助手提问" });
  await input.fill(prompt);
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect.poll(() => replies.sends.length).toBe(1);
  emit(replies, "answer", { content: "第一段" });
  await expect(page.locator(".authoring-message.is-assistant")).toContainText("第一段");
  // 服务端仍在后台生成：刷新后从对话详情的 latest_reply 接上，不再重发
  const replyId = replies.sends[0].reply_id;
  fixture.detail.latest_reply = { reply_id: replyId, status: "running", content: prompt, status_message: "正在整理资料…", answer: "第一段", started_at: fixture.session.created_at };
  const subscribed = replies.authoringSubscribes;
  await page.reload();
  await expect(page.locator(".authoring-message.is-assistant")).toContainText("第一段");
  await expect(page.locator(".authoring-message.is-user")).toContainText(prompt);
  await expect(page.getByRole("log")).toHaveAttribute("aria-busy", "true");
  await expect.poll(() => replies.authoringSubscribes).toBeGreaterThan(subscribed);
  expect(replies.sends).toHaveLength(1);
  emit(replies, "answer", { content: "第一段，第二段。" });
  await expect(page.locator(".authoring-message.is-assistant")).toContainText("第二段");
  fixture.detail.messages = [fixture.message("user", prompt), fixture.message("assistant", "第一段，第二段。")];
  fixture.detail.latest_reply = null;
  emit(replies, "complete", { session: fixture.session, message: fixture.detail.messages[1], proposal: null });
  await expect(page.getByRole("log")).toHaveAttribute("aria-busy", "false");
  await expect(page.locator(".authoring-message.is-user")).toHaveCount(1);
  await expect(page.locator(".authoring-message.is-assistant")).toHaveCount(1);

  // 再发一条，服务端随后重启：刷新后既不在生成、也没有保存，草稿回到输入框
  const next = "灯塔的守塔人是谁？";
  await input.fill(next);
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect.poll(() => replies.sends.length).toBe(2);
  await page.reload();
  await expect(input).toHaveValue(next);
  await expect(page.getByRole("log")).toHaveAttribute("aria-busy", "false");
  expect(replies.sends).toHaveLength(2);
});
