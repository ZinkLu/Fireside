import assert from "node:assert/strict";
import { test } from "node:test";
import { selectLobbyGames, sortRecentGames } from "./playGames.ts";

test("sortRecentGames orders by updated_at descending and keeps tie order", () => {
  const sorted = sortRecentGames([
    { id: "g1", updated_at: "2026-11-26T01:00:00Z" },
    { id: "g2", updated_at: "2026-11-26T03:00:00Z" },
    { id: "g3", updated_at: "2026-11-26T03:00:00Z" },
    { id: "g4", updated_at: "2026-11-26T02:00:00Z" },
  ]);

  assert.deepEqual(sorted.map((game) => game.id), ["g2", "g3", "g4", "g1"]);
});

test("selectLobbyGames excludes the featured game from recent, even when an ended game is newer", () => {
  const { recent, activeCount, current } = selectLobbyGames([
    { id: "ended-newest", status: "ended", updated_at: "2026-11-26T05:00:00Z" },
    { id: "active-older", status: "active", updated_at: "2026-11-26T02:00:00Z" },
    { id: "active-newer", status: "active", updated_at: "2026-11-26T04:00:00Z" },
  ]);

  assert.equal(current?.id, "active-newer");
  assert.equal(activeCount, 2);
  assert.deepEqual(recent.map((game) => game.id), ["ended-newest", "active-older"]);
});

test("selectLobbyGames returns no current game when only ended games or no games exist", () => {
  const endedOnly = selectLobbyGames([
    { id: "ended-1", status: "ended", updated_at: "2026-11-26T01:00:00Z" },
    { id: "ended-2", status: "ended", updated_at: "2026-11-26T02:00:00Z" },
  ]);

  assert.equal(endedOnly.current, undefined);
  assert.equal(endedOnly.activeCount, 0);
  assert.deepEqual(endedOnly.recent.map((game) => game.id), ["ended-2", "ended-1"]);

  const empty = selectLobbyGames([]);
  assert.equal(empty.current, undefined);
  assert.equal(empty.activeCount, 0);
  assert.deepEqual(empty.recent, []);
});
