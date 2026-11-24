import assert from "node:assert/strict";
import { test } from "node:test";
import { formatWhen } from "./dates.ts";

const now = new Date(2026, 9, 31, 4, 50);

test("today and yesterday name the day and keep the minute", () => {
  assert.equal(formatWhen(new Date(2026, 9, 31, 0, 5), now), "今天 00:05");
  assert.equal(formatWhen(new Date(2026, 9, 30, 23, 59), now), "昨天 23:59");
});

test("older dates drop the time, and the year only within this year", () => {
  assert.equal(formatWhen(new Date(2026, 9, 29, 12, 0), now), "10 月 29 日");
  assert.equal(formatWhen(new Date(2025, 11, 31, 12, 0), now), "2025 年 12 月 31 日");
});

test("accepts the ISO strings the API sends", () => {
  assert.equal(formatWhen(new Date(2026, 9, 31, 4, 0).toISOString(), now), "今天 04:00");
});
