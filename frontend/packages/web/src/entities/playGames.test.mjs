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

test("selectLobbyGames picks only the most recently updated active game while keeping all games in recent", () => {
  const { recent, active, current } = selectLobbyGames([
    { id: "ended-newest", status: "ended", updated_at: "2026-11-26T05:00:00Z" },
    { id: "active-older", status: "active", updated_at: "2026-11-26T02:00:00Z" },
    { id: "active-newer", status: "active", updated_at: "2026-11-26T04:00:00Z" },
  ]);

  assert.equal(current?.id, "active-newer");
  assert.deepEqual(active.map((game) => game.id), ["active-newer", "active-older"]);
  assert.deepEqual(recent.map((game) => game.id), ["ended-newest", "active-newer", "active-older"]);
});

test("selectLobbyGames returns no current game when only ended games or no games exist", () => {
  const endedOnly = selectLobbyGames([
    { id: "ended-1", status: "ended", updated_at: "2026-11-26T01:00:00Z" },
    { id: "ended-2", status: "ended", updated_at: "2026-11-26T02:00:00Z" },
  ]);

  assert.equal(endedOnly.current, undefined);
  assert.deepEqual(endedOnly.active, []);
  assert.deepEqual(endedOnly.recent.map((game) => game.id), ["ended-2", "ended-1"]);

  const empty = selectLobbyGames([]);
  assert.equal(empty.current, undefined);
  assert.deepEqual(empty.active, []);
  assert.deepEqual(empty.recent, []);
});
