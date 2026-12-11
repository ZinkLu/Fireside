import assert from "node:assert/strict";
import { test } from "node:test";
import { mergeRecentGames } from "./playGames.ts";

test("recent pages retain server order and the first copy of a game repeated across pages", () => {
  const latest = { id: "g2", title: "Latest title" };

  const pages = [
    { items: [{ id: "g3", title: "New game" }, latest] },
    { items: [{ id: "g2", title: "Old title" }, { id: "g1", title: "Earlier game" }] },
  ];

  const result = mergeRecentGames(pages);
  assert.deepEqual(result.map(game => game.id), ["g3", "g2", "g1"]);
  assert.equal(result[1], latest);
  assert.equal(pages[1].items.length, 2);
  assert.deepEqual(mergeRecentGames([{ items: [] }]), []);
});
