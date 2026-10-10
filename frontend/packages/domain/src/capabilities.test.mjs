import assert from "node:assert/strict";
import { test } from "node:test";
import { asSeatOf, canSee } from "./capabilities.ts";

// 守护的不变式（权限矩阵的前端侧，编剧与 TRPG 共用；架构原则：不可见信息不进角色上下文）：
// 1. 作者视图全知：每个 Feature 一律可见（隐秘设定、他人私下、费用……都是作者侧能力）。
// 2. 席位视图（作者进入角色视图预览）只保留回到作者侧的导航（书房、全局设置）；
//    一切创作、结算与隐秘信息入口全部隐藏——席位不该看到的，UI 上连入口都不能出现。
// 3. 锁定的席位（访客标签页身份）连导航也没有：完全禁锢在舞台里。
// 4. 可见性单调：锁定席位可见 ⇒ 席位可见 ⇒ 作者可见。
// 5. asSeatOf 把视图折算成服务端 as_seat 参数：作者是 "author"，席位（含锁定）始终是自己的 seatId。
// canSee 只决定"显示什么"，"给什么"由服务端 as_seat 裁决——这里只守护入口可见性。
// 新增 Feature 必须在此登记并显式决定席位可见性，防止新功能默认漏出给席位。

const FEATURES = [
  "direction", "summary", "candidates", "conflicts", "reminders", "annotations",
  "lines", "compare", "insights", "export", "channelSettings", "secretFacts", "usage",
  "runControls", "seatSwitch", "privateInsetOthers", "directorNotes", "globalSettings", "study", "agents",
];
const seat = { kind: "seat", seatId: "seat_x", entityId: "entity_x", displayName: "角色甲" };
const guest = { ...seat, locked: true };

test("the author view is omniscient across every feature", () => {
  for (const f of FEATURES) assert.equal(canSee({ kind: "author" }, f), true, f);
});

test("a seat view keeps only the navigation back to the author side", () => {
  for (const f of FEATURES) assert.equal(canSee(seat, f), f === "globalSettings" || f === "study", f);
  // 架构原则的入口侧：隐秘设定、他人私下、导演注记、费用与推演控制绝不向席位露出。
  assert.equal(canSee(seat, "secretFacts"), false);
  assert.equal(canSee(seat, "privateInsetOthers"), false);
  assert.equal(canSee(seat, "directorNotes"), false);
  assert.equal(canSee(seat, "usage"), false);
});

test("a locked guest seat cannot see anything at all", () => {
  for (const f of FEATURES) assert.equal(canSee(guest, f), false, f);
});

test("visibility is monotonic from locked seat to seat to author", () => {
  for (const f of FEATURES) {
    if (canSee(guest, f)) assert.equal(canSee(seat, f), true, f);
    if (canSee(seat, f)) assert.equal(canSee({ kind: "author" }, f), true, f);
  }
});

test("asSeatOf maps view modes onto the server as_seat parameter", () => {
  assert.equal(asSeatOf({ kind: "author" }), "author");
  assert.equal(asSeatOf(seat), "seat_x");
  assert.equal(asSeatOf(guest), "seat_x"); // 锁定不改变身份：访客仍以自己的席位向服务端查询
});
