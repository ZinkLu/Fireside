import test from "node:test";
import assert from "node:assert/strict";
import { supportsMediaPurpose } from "./mediaModelOptions.ts";

test("speech models are offered for voice without being offered for music or sound effects", () => {
  const speech = { modality: "audio", capabilities: ["text_to_speech"] };
  assert.equal(supportsMediaPurpose(speech, "voice"), true);
  for (const purpose of ["bgm", "ambience", "sfx", "portrait"]) assert.equal(supportsMediaPurpose(speech, purpose), false);
});

test("ambience accepts music and effects; legacy models without capabilities keep modality compatibility", () => {
  assert.equal(supportsMediaPurpose({ modality: "audio", capabilities: ["text_to_music"] }, "ambience"), true);
  assert.equal(supportsMediaPurpose({ modality: "audio", capabilities: ["text_to_sfx"] }, "ambience"), true);
  assert.equal(supportsMediaPurpose({ modality: "audio", capabilities: [] }, "voice"), true);
  assert.equal(supportsMediaPurpose({ modality: "image" }, "voice"), false);
});
