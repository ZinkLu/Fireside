import assert from "node:assert/strict";
import { test } from "node:test";
import { sceneTimeView } from "./sceneTime.ts";

test("scene time maps Chinese watch words to the night sky", () => {
  assert.deepEqual(sceneTimeView("雪夜 · 三更"), { phase: "night", position: 94 });
  assert.deepEqual(sceneTimeView("黄昏，城门将闭"), { phase: "dusk", position: 76 });
  assert.deepEqual(sceneTimeView("正午"), { phase: "day", position: 50 });
  assert.deepEqual(sceneTimeView("拂晓"), { phase: "dawn", position: 22 });
});

test("scene time derives sky and marker position from an explicit clock", () => {
  assert.deepEqual(sceneTimeView("第二日 09:00"), { phase: "day", position: 38 });
  assert.deepEqual(sceneTimeView("下午 7:30"), { phase: "dusk", position: 81 });
  assert.deepEqual(sceneTimeView("清晨 06:00"), { phase: "dawn", position: 25 });
  assert.deepEqual(sceneTimeView("23:15"), { phase: "night", position: 97 });
});

test("scene time never depends on a new backend field or the wall clock", () => {
  const first = sceneTimeView("未知时刻");
  assert.deepEqual(first, sceneTimeView("未知时刻"));
  assert.ok(first.position >= 0 && first.position <= 100);
});
