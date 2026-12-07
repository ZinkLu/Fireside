import assert from "node:assert/strict";
import { test } from "node:test";
import { resolveTableDock } from "./tableDock.ts";

const AI_GM_SEATS = [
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
  pace: "free",
  busy: false,
  working_seat_id: null,
  error: null,
  my_seat_id: "p1",
  me_role: "player",
  pending_speakers: [],
  pending_roll_seat_id: null,
  seats: AI_GM_SEATS,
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

test("player skip uses explicit pass semantics instead of AI continue availability", () => {
  // Free mode permits an explicit pass even when no AI step is currently available.
  const idle = resolveTableDock({
    game: baseGame,
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(idle.canPlayerSkip, true);
  assert.equal(idle.statusMessage, undefined);

  // Turns mode permits pass at the head of the queue, independently of /continue.
  const calledOnHuman = resolveTableDock({
    game: { ...baseGame, pace: "turns", pending_speakers: ["p1"] },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(calledOnHuman.canPlayerSkip, true);

  const waitingForOther = resolveTableDock({
    game: { ...baseGame, pace: "turns", pending_speakers: ["p2", "p1"] },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(waitingForOther.canPlayerSkip, false);

  const humanGm = resolveTableDock({
    game: { ...baseGame, seats: HUMAN_GM_SEATS },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(humanGm.canPlayerSkip, true);

  // Playback and pending rolls keep their own separate primary actions.
  const withRoll = resolveTableDock({
    game: { ...baseGame, pending_roll_seat_id: "p1" },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(withRoll.canPlayerSkip, false);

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
  assert.equal(spectatorBusy.statusMessage, "GM 正在铺陈…");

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

test("paused and turns-mode waiting states surface quiet status copy and error retry gating", () => {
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
    game: { ...baseGame, pace: "turns", pending_speakers: ["p2"] },
    hasLocalWork: false,
    composerFocused: false,
    hasComposerDraft: false,
  });

  assert.equal(turnsOther.statusMessage, "等冯二娘开口");
});
