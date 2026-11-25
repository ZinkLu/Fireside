import assert from "node:assert/strict";
import { test } from "node:test";
import {
  authoringStarters,
  buildResolutionPayload,
  conflictFields,
  conflictReasonLabel,
  formatAuthoringStatus,
  formatTreeNodes,
  hasReviewConflicts,
  initialManualDraft,
  latestProposal,
  operationChanges,
  proposalPrompt,
  safeCitationUrl,
  splitPickedOperations,
  validSelection,
} from "./model.ts";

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

test("conflict helpers format three-way fields, tree paths, manual drafts and partial selections", () => {
  const conflict = {
    reason: "body_conflict",
    detail: "Overlap",
    conflicting_fields: ["body_markdown"],
    base: { body_markdown: "Base para" },
    ours: { body_markdown: "AI para" },
    theirs: { body_markdown: "Author para" },
    current_fingerprint: "fp_123",
  };

  assert.match(conflictReasonLabel("body_conflict"), /修改/);
  assert.match(conflictReasonLabel("missing_baseline"), /不可用/);
  const rows = conflictFields(conflict);
  assert.deepEqual(rows, [{ key: "body_markdown", label: "正文", base: "Base para", ours: "AI para", theirs: "Author para" }]);

  const op = { action: "update_entity", entity_id: "ent_1", body_markdown: "AI para", merge_status: "needs_review", conflict };
  const draftTheirs = initialManualDraft(op, "theirs");
  assert.equal(draftTheirs.body_markdown, "Author para");
  const draftOurs = initialManualDraft(op, "ours");
  assert.equal(draftOurs.body_markdown, "AI para");

  const payload = buildResolutionPayload(1, "manual", conflict, { body_markdown: "Combined para" });
  assert.deepEqual(payload, { operation_index: 1, choice: "manual", expected_fingerprint: "fp_123", body_markdown: "Combined para" });

  const proposal = {
    status: "pending",
    operations: [
      { action: "update_entity", entity_id: "ent_0", merge_status: "clean" },
      op,
    ],
  };

  assert.equal(hasReviewConflicts(proposal), true);
  assert.deepEqual(splitPickedOperations(proposal, [0, 1]), { clean: [0], conflicts: [1] });

  const treeText = formatTreeNodes(
    [{ id: "fld_1", kind: "folder", name: "Orders", parent_id: null }, { id: "ent_1", kind: "file", name: "", parent_id: "fld_1" }],
    { ent_1: "Sage" },
  );

  assert.match(treeText, /\[文件夹\] Orders/);
  assert.match(treeText, /Orders\/Sage/);
});

test("status formatter localizes structured codes with document args and falls back to raw message without code", () => {
  assert.equal(formatAuthoringStatus({ message: "Editing document", code: "editing_document", args: { name: "Sage" } }), "正在修改《Sage》…");
  assert.equal(formatAuthoringStatus({ message: "Reading document", code: "reading_document", args: { name: "Warlock" } }), "正在阅读《Warlock》…");
  assert.equal(formatAuthoringStatus({ message: "Reading document", code: "reading_document" }), "正在阅读文档…");
  assert.equal(formatAuthoringStatus({ message: "Organizing directory", code: "organizing_directory" }), "正在整理目录结构…");
  assert.equal(formatAuthoringStatus({ message: "正在连接创作助手…" }), "正在连接创作助手…");
  assert.equal(formatAuthoringStatus({ message: "Custom status" }), "Custom status");
});
