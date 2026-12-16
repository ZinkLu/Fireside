import assert from "node:assert/strict";
import { test } from "node:test";
import { resolveTableDock, workingLabel } from "./tableDock.ts";

const WORLD_INTERPRETER_SEATS = [
  { id: "gm", role: "gm", name: "GM", occupant_kind: "ai" },
  { id: "p1", role: "player", name: "方小满", occupant_kind: "human" },
  { id: "p2", role: "player", name: "冯二娘", occupant_kind: "ai" },
];

const HUMAN_GM_SEATS = [
  { id: "gm", role: "gm", name: "GM", occupant_kind: "human" },
  { id: "p1", role: "player", name: "方小满", occupant_kind: "human" },
  { id: "p2", role: "player", name: "冯二娘", occupant_kind: "ai" },
];

const baseGame = {
  status: "active",
  pace: "active",
  busy: false,
  working_seat_id: null,
  error: null,
  my_seat_id: "p1",
  me_role: "player",
  pending_speakers: [],
  pending_roll_seat_id: null,
  seats: WORLD_INTERPRETER_SEATS,
};

test("unread local beats switch dock to full playback card unless typing protection is active", () => {
  const full = resolveTableDock({
    game: baseGame,
    hasLocalWork: true,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(full.fullPlaybackCard, true);
  assert.equal(full.compactPlaybackNotice, false);
  assert.equal(full.canPlayerSkip, false);

  const focused = resolveTableDock({
    game: baseGame,
    hasLocalWork: true,
    composerFocused: true,
    hasComposerDraft: false,
  });

  assert.equal(focused.fullPlaybackCard, false);
  assert.equal(focused.compactPlaybackNotice, true);

  const drafted = resolveTableDock({
    game: baseGame,
    hasLocalWork: true,
    composerFocused: false,
    hasComposerDraft: true,
  });

  assert.equal(drafted.fullPlaybackCard, false);
  assert.equal(drafted.compactPlaybackNotice, true);
});

test("a seated player speaks and passes only at the head of the GM's queue", () => {
  // Without the floor the player cannot cut in; an idle AI table offers to take the next step instead.
  const idle = resolveTableDock({
    game: baseGame,
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(idle.canPlayerSpeak, false);
  assert.equal(idle.canPlayerSkip, false);
  assert.equal(idle.playerCanAdvance, true);
  assert.equal(idle.statusMessage, "故事在等下一步");

  const calledOnHuman = resolveTableDock({
    game: { ...baseGame, pending_speakers: ["p1"] },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(calledOnHuman.canPlayerSpeak, true);
  assert.equal(calledOnHuman.canPlayerSkip, true);
  assert.equal(calledOnHuman.playerCanAdvance, false);
  assert.equal(calledOnHuman.statusMessage, undefined);

  const waitingForOther = resolveTableDock({
    game: { ...baseGame, pending_speakers: ["p2", "p1"] },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(waitingForOther.canPlayerSpeak, false);
  assert.equal(waitingForOther.canPlayerSkip, false);
  assert.equal(waitingForOther.statusMessage, "等冯二娘开口");

  const humanGm = resolveTableDock({
    game: { ...baseGame, seats: HUMAN_GM_SEATS },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(humanGm.canPlayerSkip, false);
  assert.equal(humanGm.playerCanAdvance, false);
  assert.equal(humanGm.statusMessage, "等 GM 叙述");

  const paused = resolveTableDock({
    game: { ...baseGame, pace: "paused", pending_speakers: ["p1"] },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(paused.canPlayerSpeak, false);
  assert.equal(paused.canPlayerSkip, false);

  // Playback and pending rolls keep their own separate primary actions.
  const withRoll = resolveTableDock({
    game: { ...baseGame, pending_roll_seat_id: "p1" },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(withRoll.canPlayerSkip, false);
  assert.equal(withRoll.playerCanAdvance, false);

  const reading = resolveTableDock({
    game: baseGame,
    hasLocalWork: true,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(reading.canPlayerSkip, false);
});

test("spectator receives clickable advance when AI is idle and quiet status while busy or waiting on humans", () => {
  const spectatorIdle = resolveTableDock({
    game: { ...baseGame, my_seat_id: null, me_role: null },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(spectatorIdle.spectatorCanAdvance, true);
  assert.equal(spectatorIdle.statusMessage, undefined);

  const spectatorBusy = resolveTableDock({
    game: { ...baseGame, my_seat_id: null, me_role: null, busy: true, working_seat_id: "gm" },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(spectatorBusy.spectatorCanAdvance, false);
  assert.equal(spectatorBusy.statusMessage, "旁白正在铺陈…");

  // The working phase tells backstage preparation and thinking apart from arriving text.
  const phaseCopy = (working_seat_id, working_phase) => resolveTableDock({
    game: { ...baseGame, my_seat_id: null, me_role: null, busy: true, working_seat_id, working_phase },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  }).statusMessage;

  assert.equal(phaseCopy("gm", "preparing"), "幕后正在准备…");
  assert.equal(phaseCopy("gm", "thinking"), "旁白正在构思…");
  assert.equal(phaseCopy("gm", "narrating"), "旁白正在铺陈…");
  assert.equal(phaseCopy("p2", "thinking"), "冯二娘正在斟酌…");
  assert.equal(phaseCopy("p2", "narrating"), "冯二娘正在落笔…");

  const spectatorWaitingHuman = resolveTableDock({
    game: { ...baseGame, my_seat_id: null, me_role: null, pending_speakers: ["p1"] },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(spectatorWaitingHuman.spectatorCanAdvance, false);
  assert.equal(spectatorWaitingHuman.statusMessage, "等方小满开口");
});

test("ended games finish draining local unread beats before switching to the ended dock strip", () => {
  const stillReading = resolveTableDock({
    game: { ...baseGame, status: "ended" },
    hasLocalWork: true,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(stillReading.showEnded, false);
  assert.equal(stillReading.fullPlaybackCard, true);

  const finished = resolveTableDock({
    game: { ...baseGame, status: "ended" },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(finished.showEnded, true);
  assert.equal(finished.fullPlaybackCard, false);
});

test("paused and queued waiting states surface quiet status copy and error retry gating", () => {
  const paused = resolveTableDock({
    game: { ...baseGame, pace: "paused", error: "timeout" },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(paused.statusMessage, "GM 暂停了这一局");
  assert.equal(paused.canRetryError, false);

  const errorActive = resolveTableDock({
    game: { ...baseGame, error: "timeout" },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(errorActive.canRetryError, true);

  const turnsOther = resolveTableDock({
    game: { ...baseGame, pending_speakers: ["p2"] },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(turnsOther.statusMessage, "等冯二娘开口");
});

test("backstage preparation reads the same before the opening and when the Director refreshes mid-game", () => {
  const hostSeat = WORLD_INTERPRETER_SEATS[0];
  const player = WORLD_INTERPRETER_SEATS[2];

  // The Narrator's opening waits for the brief; a later refresh reports the same phase, possibly without a worker.
  for (const worker of [hostSeat, undefined]) {
    assert.equal(workingLabel(worker, "preparing"), "幕后正在准备");
    assert.doesNotMatch(workingLabel(worker, "preparing"), /开场/);
  }

  // The feed's thinking cue and the dock share these labels; only the dock adds an ellipsis.
  assert.equal(workingLabel(hostSeat, "thinking"), "旁白正在构思");
  assert.equal(workingLabel(hostSeat, "narrating"), "旁白正在铺陈");
  assert.equal(workingLabel(player, "thinking"), "冯二娘正在斟酌");
  assert.equal(workingLabel(player, "narrating"), "冯二娘正在落笔");
  assert.equal(workingLabel(undefined, "thinking"), "正在推进这一局");
});
