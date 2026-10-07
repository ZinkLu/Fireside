import assert from "node:assert/strict";
import { test } from "node:test";
import { createAnnouncementThrottle } from "./announcementThrottle.ts";

test("a continuous stream announces its latest count every two seconds without postponement", (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 0 });
  const announced = [];
  const throttle = createAnnouncementThrottle((text) => announced.push({ text, at: Date.now() }));
  throttle.update("1");
  t.mock.timers.tick(1000);
  throttle.update("2");
  t.mock.timers.tick(999);
  assert.deepEqual(announced, []);
  t.mock.timers.tick(1);
  assert.deepEqual(announced, [{ text: "2", at: 2000 }]);
  throttle.update("3");
  t.mock.timers.tick(1000);
  throttle.update("4");
  t.mock.timers.tick(1000);
  assert.deepEqual(announced, [{ text: "2", at: 2000 }, { text: "4", at: 4000 }]);
});

test("updates after an idle interval may announce immediately, then respect the next interval", (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 0 });
  const announced = [];
  const throttle = createAnnouncementThrottle((text) => announced.push({ text, at: Date.now() }));
  throttle.update("1");
  t.mock.timers.tick(2000);
  t.mock.timers.tick(3000);
  throttle.update("2");
  t.mock.timers.tick(0);
  throttle.update("3");
  t.mock.timers.tick(1999);
  assert.deepEqual(announced, [{ text: "1", at: 2000 }, { text: "2", at: 5000 }]);
  t.mock.timers.tick(1);
  assert.equal(announced.at(-1).at, 7000);
});

test("unmounting cancels queued and future announcements", (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 0 });
  const announced = [];
  const throttle = createAnnouncementThrottle((text) => announced.push(text));
  throttle.update("before unmount");
  throttle.cancel();
  throttle.update("after unmount");
  t.mock.timers.tick(4000);
  assert.deepEqual(announced, []);
});
