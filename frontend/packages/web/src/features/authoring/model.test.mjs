import assert from "node:assert/strict";
import { test } from "node:test";
import { latestProposal, operationChanges, proposalPrompt, safeCitationUrl, validSelection } from "./model.ts";

test("source links only allow HTTP and HTTPS navigation", () => {
  assert.equal(safeCitationUrl("https://example.com/source?q=chapter"), "https://example.com/source?q=chapter");
  for (const value of ["javascript:alert(1)", "data:text/html,hi", "file:///etc/passwd", "//example.com", "invalid", null]) assert.equal(safeCitationUrl(value), undefined);
});
test("selection creation accepts a short trimmed phrase and rejects full passages", () => {
  assert.equal(validSelection("  灰塔议会 \n"), "灰塔议会");
  assert.equal(validSelection(" \n "), "");
  assert.equal(validSelection("字".repeat(160)), "字".repeat(160));
  assert.equal(validSelection("字".repeat(161)), "");
});
test("profile review compares only submitted fields, preserving untouched fields", () => {
  const changes = operationChanges({ action: "update_entity", entity_id: "e1", profile: { persona: "谨慎", voice: null, initial_beliefs: null }, before: { name: "守望者", profile: { persona: "急躁", voice: "低声", initial_beliefs: ["灰塔安全"] } } });
  assert.deepEqual(changes, [{ key: "profile", label: "人物设定", before: "性格与习惯：急躁", after: "性格与习惯：谨慎" }]);
});
test("empty text is shown as a real clearing change but omitted nulls do not erase fields", () => {
  assert.deepEqual(operationChanges({ action: "update_entity", summary: "", description: null, before: { summary: "旧简介", description: "保留" } }), [{ key: "summary", label: "简介", before: "旧简介", after: "" }]);
});
test("knowledge scope is readable and preserves named secret audiences", () => {
  const make = (knowledge) => operationChanges({ action: "create_fact", knowledge }, { e1: "黎娜" })[0].after;
  assert.equal(make({ scope: "common", known_by: [] }), "公开设定");
  assert.equal(make({ scope: "secret", known_by: [] }), "仅作者知晓");
  assert.equal(make({ scope: "secret", known_by: ["e1"] }), "指定人物知晓：黎娜");
});
test("follow-up prompt carries reviewed changes without API JSON or snapshot data", () => {
  const prompt = proposalPrompt({ summary: "完善守望者", operations: [{ action: "update_entity", entity_id: "ent-private-id", profile: { persona: "谨慎" }, before: { name: "守望者", profile: { persona: "急躁" } } }] });
  assert.match(prompt, /修改词条/);
  assert.match(prompt, /性格与习惯：谨慎/);
  assert.doesNotMatch(prompt, /entity_id|ent-private-id|before|急躁|\{|\}/);
});
test("server revisions supersede cached local proposal edits", () => {
  const initial = { id: "p1", revision: 2, status: "pending" };
  assert.equal(latestProposal(initial, { id: "p1", revision: 1, status: "pending" }), initial);
  const edited = { id: "p1", revision: 3, status: "pending" };
  assert.equal(latestProposal(initial, edited), edited);
  const applied = { id: "p1", revision: 2, status: "applied" };
  assert.equal(latestProposal(applied, initial), applied);
  assert.equal(latestProposal(initial, applied), applied);
});
