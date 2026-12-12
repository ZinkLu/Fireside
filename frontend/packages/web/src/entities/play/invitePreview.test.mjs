import assert from "node:assert/strict";
import test from "node:test";
import { claimErrorMessage, formatHostingMode, formatSeatedCount, resolveJoinPreview } from "./invitePreview.ts";

const samplePortrait = {
  key: "a".repeat(64),
  width: 512,
  height: 512,
  face: "face-128-32-256",
};

test("resolveJoinPreview handles loading and empty invite codes without showing a claim view", () => {
  assert.deepEqual(
    resolveJoinPreview("abc123", { isPending: true, error: null }),
    { kind: "loading" },
  );

  const missing = resolveJoinPreview("   ", { isPending: true, error: null });
  assert.equal(missing.kind, "not_found");
  assert.equal(missing.retryable, false);
});

test("resolveJoinPreview formats valid invites with portrait, hosting mode, and seated count", () => {
  const aiView = resolveJoinPreview("valid-code", {
    isPending: false,
    error: null,
    data: {
      status: "valid",
      expires_at: "2026-12-10T00:00:00Z",
      game_title: "雪夜重逢",
      module_title: "春风亭·雪夜刀",
      seat_name: "方小满",
      seat_summary: "二十二岁的年轻剑客，县城镖局出身。",
      seat_portrait: samplePortrait,
      hosting_mode: "ai",
      seated_count: 1,
    },
  });

  assert.deepEqual(aiView, {
    kind: "valid",
    gameTitle: "雪夜重逢",
    moduleTitle: "春风亭·雪夜刀",
    seatName: "方小满",
    seatSummary: "二十二岁的年轻剑客，县城镖局出身。",
    seatPortrait: samplePortrait,
    hostingLabel: "AI 主持",
    seatedLabel: "已入座 1 人",
    expiresAt: "2026-12-10T00:00:00Z",
  });

  const humanNoPortrait = resolveJoinPreview("valid-human", {
    isPending: false,
    error: null,
    data: {
      status: "valid",
      expires_at: "2026-12-10T00:00:00Z",
      game_title: "黑港来信",
      module_title: "黑港来信",
      seat_name: "玛拉",
      seat_summary: "",
      seat_portrait: null,
      hosting_mode: "human",
      seated_count: 0,
    },
  });

  assert.equal(humanNoPortrait.kind, "valid");
  assert.equal(humanNoPortrait.hostingLabel, "真人主持");
  assert.equal(humanNoPortrait.seatedLabel, "已入座 0 人");
  assert.equal(humanNoPortrait.seatPortrait, null);
});

test("resolveJoinPreview returns terminal states without claim view for expired, claimed, occupied, and 404 invites", () => {
  for (const [status, expectedTitle] of [
    ["expired", "邀请已过期"],
    ["claimed", "邀请已被使用"],
    ["seat_occupied", "座位已被占用"],
  ]) {
    const view = resolveJoinPreview("code", {
      isPending: false,
      error: null,
      data: { status, expires_at: "2026-12-10T00:00:00Z" },
    });

    assert.equal(view.kind, status);
    assert.equal(view.title, expectedTitle);
    assert.equal(view.retryable, false);
  }

  const notFound = resolveJoinPreview("unknown", {
    isPending: false,
    error: { status: 404, code: "E_NOT_FOUND", message: "找不到这项内容" },
  });

  assert.equal(notFound.kind, "not_found");
  assert.equal(notFound.title, "邀请无效或已失效");
  assert.equal(notFound.retryable, false);
});

test("resolveJoinPreview distinguishes rate-limit and transient failures as retryable", () => {
  const throttled = resolveJoinPreview("code", {
    isPending: false,
    error: { status: 429, code: "E_VALIDATION", message: "Too many attempts" },
  });

  assert.equal(throttled.kind, "rate_limited");
  assert.equal(throttled.title, "请求过于频繁");
  assert.equal(throttled.retryable, true);

  const network = resolveJoinPreview("code", {
    isPending: false,
    error: { code: "C_NETWORK", message: "无法连接服务，请确认服务已启动" },
  });

  assert.equal(network.kind, "error");
  assert.equal(network.message, "无法连接服务，请确认服务已启动");
  assert.equal(network.retryable, true);
});

test("format helpers and claimErrorMessage cover all canonical states", () => {
  assert.equal(formatHostingMode("ai"), "AI 主持");
  assert.equal(formatHostingMode("human"), "真人主持");
  assert.equal(formatHostingMode(null), "AI 主持");
  assert.equal(formatSeatedCount(-2), "已入座 0 人");
  assert.equal(formatSeatedCount(3), "已入座 3 人");

  assert.equal(claimErrorMessage({ status: 429, code: "E_VALIDATION", message: "fallback" }), "请求过于频繁，请稍后再试。");
  assert.equal(claimErrorMessage({ status: 409, code: "E_SEAT_IN_USE", message: "fallback" }), "这个座位目前已有其他玩家入座，无法加入。");
  assert.equal(claimErrorMessage({ status: 404, code: "E_NOT_FOUND", message: "fallback" }), "这个邀请已经失效了，请向房主索要新的邀请链接。");
  assert.equal(claimErrorMessage({ status: 500, code: "E_INTERNAL", message: "操作失败，请稍后重试" }), "操作失败，请稍后重试");
});
