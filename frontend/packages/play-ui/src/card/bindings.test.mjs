import { test } from "node:test";
import assert from "node:assert/strict";
import { bindings } from "./bindings.ts";
import { parseCard } from "./parse.ts";

const seat = {
  name: "Mara",
  role: "player",
  summary: "",
  body_markdown: "",
  state: [
    { key: "hp", value: 24 },
    { key: "max_hp", value: 31 },
    { key: "ac", value: 15 },
    { key: "str", value: 16 },
    { key: "renown", value: 7 },
  ],
  state_fields: [
    { key: "hp", group: "Combat", kind: "number" },
    { key: "max_hp", group: "Combat", kind: "number" },
    { key: "ac", group: "Combat", kind: "number" },
    { key: "str", group: "abilities", kind: "number" },
  ],
  state_aliases: { health: "hp", limit: "max_hp" },
};

function bind(content) {
  const root = parseCard('<character_card version="1">' + content + "</character_card>");
  assert.ok(root);
  const { itemsFor, get } = bindings(seat, root);
  const keys = (node) => itemsFor(node).map(({ key }) => key);

  return { nodes: root.children, keys, get };
}

test("an explicit bar reserves both state keys before groups and remaining fields", () => {
  const { nodes, keys, get } = bind('<field key="hp" max="max_hp" as="bar"/><group name="Combat"/>');
  assert.equal(get("hp"), 24);
  assert.equal(get("max_hp"), 31);
  assert.deepEqual(keys(nodes[1]), ["ac"]);
  assert.deepEqual(keys(nodes[2]), ["str", "renown"]);
});

test("localized groups claim state in document order after explicit aliases anywhere in the card", () => {
  const { nodes, keys } = bind(
    '<stack><group name="战斗"/></stack><group name="Combat"/><group name="战斗"/>' +
      '<group name="六项属性"/><field key="health" max="limit" as="bar"/>',
  );

  assert.deepEqual(keys(nodes[0].children[0]), ["ac"]);
  assert.deepEqual(keys(nodes[1]), []);
  assert.deepEqual(keys(nodes[2]), []);
  assert.deepEqual(keys(nodes[3]), ["str"]);
  assert.deepEqual(keys(nodes[5]), ["renown"]);
});
