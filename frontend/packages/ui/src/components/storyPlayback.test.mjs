import assert from "node:assert/strict";
import { test } from "node:test";
import { stripOuterScriptWrapper } from "./scriptText.ts";
import { countBlockChars, countInlineChars, parseStoryBlocks, parseStoryInline } from "./storyMarkdown.ts";
import {
  advancePlayback,
  buildPlaybackBeats,
  countPendingSteps,
  describePlaybackProgress,
  flushPlaybackThrough,
  INITIAL_PLAYBACK_STATE,
  isCleanFeedAdvanceClick,
  nextBeatSpeakerLabel,
  reconcilePlayback,
} from "./storyPlayback.ts";

const measureMarkdown = (kind, text) => {
  if (kind === "narration") return countBlockChars(parseStoryBlocks(text, false));

  if (kind === "speech" || kind === "action") return countInlineChars(parseStoryInline(text, false));

  return text.length;
};

test("multi-paragraph narration and simultaneous AI speech/action split into serial beats", () => {
  const events = [
    { id: "e1", kind: "narration", text: "第一段**旁白**。\n\n第二段*旁白*。", authorSeatId: "gm" },
    { id: "e2", kind: "speech", text: "别动那壶凉茶。", authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "e3", kind: "action", text: "按住腰间剑柄。", authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "e4", kind: "speech", text: "茶里有苦杏味。", authorSeatId: "ai2", speaker: "燕十三" },
  ];

  const beats = buildPlaybackBeats(events, measureMarkdown);
  assert.equal(beats.length, 5);
  assert.deepEqual(beats.map((b) => b.beatId), ["e1#0", "e1#1", "e2", "e3", "e4"]);
  assert.equal(beats[0].visibleLength, 6);

  // Initial burst while idle releases ONLY beat 0 (paragraph 1) and queues the rest.
  let state = reconcilePlayback(INITIAL_PLAYBACK_STATE, beats);
  assert.equal(state.releasedCount, 1);
  assert.equal(state.batchStartIndex, 0);
  assert.equal(state.activeSettled, false);
  assert.equal(countPendingSteps(beats, state.releasedCount), 4);
  assert.equal(nextBeatSpeakerLabel(beats, state.releasedCount), "旁白");

  // Clicking Continue while streaming fast-forwards beat 0 without advancing cursor yet.
  let step = advancePlayback(state, beats);
  assert.equal(step.consumed, true);
  state = step.nextState;
  assert.equal(state.releasedCount, 1);
  assert.equal(state.activeSettled, true);
  assert.equal(state.activeInstant, true);

  // Next Continue releases beat 1 (paragraph 2); upcoming beat is the first AI speaker.
  step = advancePlayback(state, beats);
  state = step.nextState;
  assert.equal(state.releasedCount, 2);
  assert.equal(state.activeSettled, false);
  assert.equal(nextBeatSpeakerLabel(beats, state.releasedCount), "苏晚晴");

  // Settle and walk through AI1 speech -> AI1 action -> AI2 speech one by one.
  for (const expected of [3, 4, 5]) {
    state = { ...state, activeSettled: true };
    step = advancePlayback(state, beats);
    assert.equal(step.consumed, true);
    state = step.nextState;
    assert.equal(state.releasedCount, expected);
  }

  // Once settled at the end, Continue reports consumed=false so caller stops locally.
  state = { ...state, activeSettled: true };
  step = advancePlayback(state, beats);
  assert.equal(step.consumed, false);
});

test("own submissions flush earlier queued beats and render immediately", () => {
  const initialBeats = buildPlaybackBeats([
    { id: "e1", kind: "speech", text: "第一句", authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "e2", kind: "action", text: "动作", authorSeatId: "ai1", speaker: "苏晚晴" },
  ]);

  let state = reconcilePlayback(INITIAL_PLAYBACK_STATE, initialBeats);
  assert.equal(state.releasedCount, 1);

  const withOwn = buildPlaybackBeats([
    { id: "e1", kind: "speech", text: "第一句", authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "e2", kind: "action", text: "动作", authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "e3", kind: "speech", text: "我来回应。", authorSeatId: "me", speaker: "白小楼", isOwn: true },
  ]);

  state = reconcilePlayback(state, withOwn);
  assert.equal(state.releasedCount, 3);
  assert.equal(state.batchStartIndex, 3);
  assert.equal(state.activeSettled, true);
});

test("non-gating structural cues stay in chronological order and flow cleanly without empty clicks", () => {
  const beats = buildPlaybackBeats([
    { id: "s1", kind: "scene", text: "第二幕 · 亭中", authorSeatId: "gm" },
    { id: "r1", kind: "roll", text: "", authorSeatId: "gm" },
    { id: "n1", kind: "narration", text: "风声忽然停了。", authorSeatId: "gm" },
    { id: "st1", kind: "state", text: "体力 -2", authorSeatId: "gm" },
    { id: "n2", kind: "narration", text: "门环轻响。", authorSeatId: "gm" },
  ]);

  // First arrival releases scene + roll + narration 1 together, stopping at narration 1.
  let state = reconcilePlayback(INITIAL_PLAYBACK_STATE, beats);
  assert.equal(state.releasedCount, 3);
  assert.equal(beats[state.releasedCount - 1].eventId, "n1");
  assert.equal(countPendingSteps(beats, state.releasedCount), 1);

  // Next Continue releases state chip + narration 2 together.
  state = { ...state, activeSettled: true };
  state = advancePlayback(state, beats).nextState;
  assert.equal(state.releasedCount, 5);

  // Pure non-gating burst while idle releases immediately without holding.
  const rollsOnly = buildPlaybackBeats([
    { id: "r1", kind: "roll", text: "", authorSeatId: "gm" },
    { id: "r2", kind: "roll", text: "", authorSeatId: "gm" },
  ]);

  const rollState = reconcilePlayback(INITIAL_PLAYBACK_STATE, rollsOnly);
  assert.equal(rollState.releasedCount, 2);
  assert.equal(rollState.activeSettled, true);
});

test("draft handoff resumes mid-paragraph without rewinding and preserves later queued paragraphs", () => {
  const beats = buildPlaybackBeats([
    { id: "n1", kind: "narration", text: "一二三四五\n\n六七八九十\n\n十一十二", authorSeatId: "gm" },
  ]);

  // Draft revealed 3 visible characters (inside paragraph 0).
  const midFirst = reconcilePlayback(INITIAL_PLAYBACK_STATE, beats, { gm: 3 });
  assert.equal(midFirst.releasedCount, 1);
  assert.equal(midFirst.activeFrom, 3);
  assert.equal(midFirst.activeSettled, false);

  // Draft already revealed paragraph 0 (5 chars) + 2 chars of paragraph 1.
  const midSecond = reconcilePlayback(INITIAL_PLAYBACK_STATE, beats, { gm: 7 });
  assert.equal(midSecond.releasedCount, 2);
  assert.equal(midSecond.activeFrom, 2);
  assert.equal(midSecond.activeSettled, false);
  assert.equal(countPendingSteps(beats, midSecond.releasedCount), 1);
});

test("flushPlaybackThrough reveals queued target event for jump navigation", () => {
  const beats = buildPlaybackBeats([
    { id: "e1", kind: "speech", text: "一", authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "e2", kind: "scene", text: "断崖灯塔", authorSeatId: "gm" },
    { id: "e3", kind: "speech", text: "二", authorSeatId: "ai2", speaker: "燕十三" },
  ]);

  let state = reconcilePlayback(INITIAL_PLAYBACK_STATE, beats);
  assert.equal(state.releasedCount, 1);

  state = flushPlaybackThrough(state, beats, "e2");
  assert.equal(state.releasedCount, 2);
  assert.equal(state.batchStartIndex, 2);
  assert.equal(state.activeSettled, true);
});

test("describePlaybackProgress reports batch step ratio, next speaker, and resets across batches", () => {
  const batch1 = buildPlaybackBeats([
    { id: "e1", kind: "narration", text: "第一段。\n\n第二段。", authorSeatId: "gm" },
    { id: "e2", kind: "speech", text: "有人来了。", authorSeatId: "ai1", speaker: "苏晚晴" },
  ]);

  let state = reconcilePlayback(INITIAL_PLAYBACK_STATE, batch1);

  const streamingFirst = describePlaybackProgress({
    beats: batch1,
    state,
    pendingStepCount: countPendingSteps(batch1, state.releasedCount),
  });

  assert.deepEqual(streamingFirst, {
    title: "旁白",
    stepText: "1/3",
    actionLabel: "继续",
    progress: (1 - 0.35) / 3,
  });

  // Settle beat 0, release beat 1, settle beat 1.
  state = { ...state, activeSettled: true };
  state = advancePlayback(state, batch1).nextState;
  state = { ...state, activeSettled: true };

  const waitingForSpeech = describePlaybackProgress({
    beats: batch1,
    state,
    pendingStepCount: countPendingSteps(batch1, state.releasedCount),
  });

  assert.deepEqual(waitingForSpeech, {
    title: "苏晚晴",
    stepText: "2/3",
    actionLabel: "继续",
    progress: 2 / 3,
  });

  // Release final beat and stream it.
  state = advancePlayback(state, batch1).nextState;

  const streamingFinal = describePlaybackProgress({
    beats: batch1,
    state,
    pendingStepCount: countPendingSteps(batch1, state.releasedCount),
  });

  assert.deepEqual(streamingFinal, {
    title: "",
    stepText: "3/3",
    actionLabel: "立即显示",
    progress: (3 - 0.35) / 3,
  });

  // Settle completely -> null progress summary.
  state = { ...state, activeSettled: true };
  assert.equal(describePlaybackProgress({ beats: batch1, state, pendingStepCount: 0 }), null);

  // New batch arrives after going idle -> batchStartIndex resets to 3, so progress starts fresh at 1/2.
  const batch2 = buildPlaybackBeats([
    { id: "e1", kind: "narration", text: "第一段。\n\n第二段。", authorSeatId: "gm" },
    { id: "e2", kind: "speech", text: "有人来了。", authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "e3", kind: "speech", text: "别出声。", authorSeatId: "ai2", speaker: "燕十三" },
    { id: "e4", kind: "narration", text: "门栓轻响。", authorSeatId: "gm" },
  ]);

  state = reconcilePlayback(state, batch2);
  assert.equal(state.batchStartIndex, 3);
  state = { ...state, activeSettled: true };

  const secondBatchSummary = describePlaybackProgress({
    beats: batch2,
    state,
    pendingStepCount: countPendingSteps(batch2, state.releasedCount),
  });

  assert.deepEqual(secondBatchSummary, {
    title: "旁白",
    stepText: "1/2",
    actionLabel: "继续",
    progress: 0.5,
  });
});

test("isCleanFeedAdvanceClick blocks text selections, modifier clicks, secondary buttons, and interactive children", () => {
  const base = {
    defaultPrevented: false,
    button: 0,
    metaKey: false,
    ctrlKey: false,
    altKey: false,
    shiftKey: false,
    hasSelection: false,
    interactiveTarget: false,
  };

  assert.equal(isCleanFeedAdvanceClick(base), true);
  assert.equal(isCleanFeedAdvanceClick({ ...base, defaultPrevented: true }), false);
  assert.equal(isCleanFeedAdvanceClick({ ...base, button: 2 }), false);
  assert.equal(isCleanFeedAdvanceClick({ ...base, metaKey: true }), false);
  assert.equal(isCleanFeedAdvanceClick({ ...base, ctrlKey: true }), false);
  assert.equal(isCleanFeedAdvanceClick({ ...base, altKey: true }), false);
  assert.equal(isCleanFeedAdvanceClick({ ...base, shiftKey: true }), false);
  assert.equal(isCleanFeedAdvanceClick({ ...base, hasSelection: true }), false);
  assert.equal(isCleanFeedAdvanceClick({ ...base, interactiveTarget: true }), false);
});

test("multi-paragraph quoted speech and action strip outer wrappers to avoid doubled punctuation", () => {
  const beats = buildPlaybackBeats([
    { id: "s1", kind: "speech", text: "「第一段。\n\n第二段。」", authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "a1", kind: "action", text: "（先收剑。\n\n再拱手。）", authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "s2", kind: "speech", text: "「单段保留原样。」", authorSeatId: "ai2", speaker: "燕十三" },
  ], measureMarkdown, stripOuterScriptWrapper);

  assert.deepEqual(beats.map((beat) => beat.text), [
    "第一段。",
    "第二段。",
    "先收剑。",
    "再拱手。",
    "「单段保留原样。」",
  ]);
});

test("server beats drive playback while events stored before beats fall back to paragraphs", () => {
  const beats = buildPlaybackBeats([
    {
      id: "n1",
      kind: "narration",
      text: "钟声响起。\n\n信上写着：\n\n独自前来。",
      beats: ["钟声响起。", "信上写着：\n\n独自前来。"],
      authorSeatId: "gm",
    },
    { id: "n2", kind: "narration", text: "旧事一。\n\n旧事二。", authorSeatId: "gm" },
    { id: "s1", kind: "speech", text: "「等等。\n\n听。」", beats: ["「等等。", "听。」"], authorSeatId: "ai1", speaker: "苏晚晴" },
    { id: "s2", kind: "speech", text: "「单拍。」", beats: ["「单拍。」"], authorSeatId: "ai2", speaker: "燕十三" },
  ], measureMarkdown, stripOuterScriptWrapper);

  assert.deepEqual(beats.map((beat) => [beat.beatId, beat.text]), [
    ["n1#0", "钟声响起。"],
    // A blank line inside a server beat keeps the letter in one beat.
    ["n1#1", "信上写着：\n\n独自前来。"],
    ["n2#0", "旧事一。"],
    ["n2#1", "旧事二。"],
    ["s1#0", "等等。"],
    ["s1#1", "听。"],
    ["s2", "「单拍。」"],
  ]);
  assert.deepEqual(beats.map((beat) => beat.partCount), [2, 2, 2, 2, 2, 2, 1]);
});
