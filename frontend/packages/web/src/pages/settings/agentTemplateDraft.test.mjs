import assert from "node:assert/strict";
import test from "node:test";
import { HARNESS_NUMS, numError, templateBody, templateDraft, templateValid } from "./agentTemplateDraft.ts";

const harness = {
  spill: true,
  spill_over_chars: 8000,
  spill_preview_chars: 1000,
  compact: true,
  compact_target_fraction: 0.7,
  compact_trigger_tokens: null,
  compact_keep_tool_pairs: 3,
  compact_keep_messages: 8,
};

const template = (overrides = {}) => ({ role: "gm", model: null, system_prompt: "", loop: null, version: 1, updated_at: null, harness: { ...harness, ...overrides } });
const spec = (key) => HARNESS_NUMS.find((item) => item.key === key);
const trigger = spec("compact_trigger_tokens");

function typed(key, raw) {
  const draft = templateDraft(template());

  return { ...draft, nums: { ...draft.nums, [key]: raw } };
}

test("The compaction trigger sits with the compaction settings and may stay empty", () => {
  assert.equal(trigger.on, "compact");
  assert.equal(trigger.optional, true);
});

test("An unset compaction trigger shows empty and saves as null, which clears it", () => {
  for (const unset of [null, undefined]) {
    const draft = templateDraft(template({ compact_trigger_tokens: unset }));

    assert.equal(draft.nums.compact_trigger_tokens, "");
    assert.equal(numError(draft, trigger), undefined);
    assert.equal(templateValid(draft), true);
    assert.equal(templateBody(draft).harness.compact_trigger_tokens, null);
  }

  assert.equal(templateBody(typed("compact_trigger_tokens", "   ")).harness.compact_trigger_tokens, null);
});

test("A saved compaction trigger shows and saves as its number", () => {
  const draft = templateDraft(template({ compact_trigger_tokens: 120000 }));

  assert.equal(draft.nums.compact_trigger_tokens, "120000");
  assert.equal(templateBody(draft).harness.compact_trigger_tokens, 120000);
  assert.equal(templateBody(typed("compact_trigger_tokens", " 64000 ")).harness.compact_trigger_tokens, 64000);
});

test("The compaction trigger accepts whole numbers from 1000 to 10000000 only", () => {
  for (const raw of ["1000", "64000", "10000000"]) {
    assert.equal(numError(typed("compact_trigger_tokens", raw), trigger), undefined, raw);
  }

  for (const raw of ["999", "10000001", "1500.5", "-2000", "abc"]) {
    const draft = typed("compact_trigger_tokens", raw);

    assert.equal(numError(draft, trigger), "请填写 1000–10000000 词元，或留空。", raw);
    assert.equal(templateValid(draft), false, raw);
  }
});

test("Required harness numbers still reject an empty value", () => {
  const draft = typed("compact_keep_messages", "");

  assert.equal(numError(draft, spec("compact_keep_messages")), "请填写 2–100 条。");
  assert.equal(templateValid(draft), false);
});

test("Saving sends every harness number alongside the toggles", () => {
  assert.deepEqual(templateBody(templateDraft(template({ compact: false, compact_trigger_tokens: 5000 }))).harness, {
    ...harness,
    compact: false,
    compact_trigger_tokens: 5000,
  });
});
