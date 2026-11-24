import assert from "node:assert/strict";
import { test } from "node:test";
import { authoringStarters, latestProposal, operationChanges, proposalPrompt, safeCitationUrl, validSelection } from "./model.ts";

test("source links only allow HTTP and HTTPS navigation", () => {
  assert.equal(safeCitationUrl("https://example.com/source?q=chapter"), "https://example.com/source?q=chapter");
  for (const value of ["javascript:alert(1)", "data:text/html,hi", "file:///etc/passwd", "//example.com", "invalid", null]) assert.equal(safeCitationUrl(value), undefined);
});
test("selection creation accepts a short trimmed phrase and rejects full passages", () => {
  assert.equal(validSelection("  Gray Tower Council \n"), "Gray Tower Council");
  assert.equal(validSelection(" \n "), "");
  assert.equal(validSelection("字".repeat(160)), "字".repeat(160));
  assert.equal(validSelection("字".repeat(161)), "");
});
test("empty text is shown as a real clearing change but omitted nulls do not erase fields", () => {
  assert.deepEqual(operationChanges({ action: "update_entity", name: "", description: null, before: { name: "Old name", description: "Keep this" } }), [{ key: "name", label: "名称", before: "Old name", after: "" }]);
});

test("follow-up prompt carries reviewed changes without API JSON or snapshot data", () => {
  const prompt = proposalPrompt({ summary: "Revise the Warden", operations: [{ action: "update_entity", entity_id: "ent-private-id", summary: "cautious", before: { name: "Warden", summary: "impatient" } }] });
  assert.match(prompt, /update_entity/);
  assert.match(prompt, /summary: cautious/);
  assert.doesNotMatch(prompt, /entity_id|ent-private-id|before|impatient|\{|\}/);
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

test("built-in authoring prompts use English independently of their localized labels", () => {
  for (const starter of Object.values(authoringStarters).flat()) {
    assert.ok(starter.content.trim());
    assert.doesNotMatch(starter.content, /\p{Script=Han}/u);
    assert.notEqual(starter.content, starter.label);
  }
});
