import assert from "node:assert/strict";
import test from "node:test";
import { resolveDocumentLink, selectionActionPosition, documentSpans } from "./references.ts";

const entries = [
  { id: "ent_1", container_id: "wld_1", name: "Port Élan", aliases: ["Old Harbor"] },
  { id: "ent_2", container_id: "wld_2", name: "Otherworld", aliases: [] },
];

test("Document links are explicit, render aliases and Markdown links, and leave code and plain matches alone", () => {
  const parts = documentSpans("Port Élan [[Port Élan|Harbor]] [Old Harbor](wiki:ent_1) `[[Port Élan]]` **Background** \\[[Port Élan]]");
  assert.equal(parts.filter((p) => p.kind === "link").length, 2);
  assert.deepEqual(parts[1], { kind: "link", target: "wiki:Port Élan", text: "Harbor" });
  assert.ok(parts.some((p) => p.kind === "code" && p.text === "[[Port Élan]]"));
});

test("Document resolution respects world, visibility, ambiguous names, invalid encodings and safe URL schemes", () => {
  for (const target of ["wiki:Port Élan", "wiki:Old Harbor", "wiki:Port%20%C3%89lan"]) assert.deepEqual(resolveDocumentLink(target, "wld_1", entries), { kind: "entry", id: "ent_1" });

  for (const target of ["wiki:ent_1", "/worlds/wld_1?entity=ent_1", "wiki:ent_2", "wiki:Old Town", "wiki:%", "wiki:", "/worlds/wld_2?entity=ent_1", "javascript:alert(1)", "data:text/html,test", "//example.org"]) assert.deepEqual(resolveDocumentLink(target, "wld_1", entries), { kind: "missing" });
  assert.equal(resolveDocumentLink("wiki:Port Élan", "wld_1", [...entries, { ...entries[0], id: "duplicate" }]).kind, "missing");
  assert.equal(resolveDocumentLink("https://example.org/wiki", "wld_1", entries).kind, "external");
});

test("Selection action remains beside the pointer and inside narrow and wide screens", () => {
  for (const [width, height] of [[390, 844], [1280, 800]]) for (const [x, y] of [[0, 0], [width, height], [width / 2, height / 2]]) {
    const p = selectionActionPosition(x, y, width, height);
    assert.ok(p.left >= 8 && p.top >= 8 && p.left + 148 <= width - 8 && p.top + 40 <= height - 8);
  }
});

const linkCases = [
  {
    name: "single-entry-link",
    text: "[[ent_01H|Display name]] followed by text",
    expected: [{ kind: "link", text: "Display name", target: "wiki:ent_01H" }],
  },
  {
    name: "bare-entry-link-uses-target-as-label",
    text: "[[ent_01H]] by itself",
    expected: [{ kind: "link", text: "ent_01H", target: "wiki:ent_01H" }],
  },
  {
    name: "name-placeholder",
    text: "Visit [[Checkpoint]], an unknown place.",
    expected: [{ kind: "link", text: "Checkpoint", target: "wiki:Checkpoint" }],
  },
  {
    name: "wiki-inline-link",
    text: "Read [Display name](wiki:ent_01H) here.",
    expected: [{ kind: "link", text: "Display name", target: "wiki:ent_01H" }],
  },
  {
    name: "external-link",
    text: "See the [external page](https://example.com/x).",
    expected: [{ kind: "link", text: "external page", target: "https://example.com/x" }],
  },
  {
    name: "code-span-protects",
    text: "`A code literal such as [[ent_01H]] stays plain`",
    expected: [],
  },
  {
    name: "escaped-bracket",
    text: "\\[[ent_01H]] is escaped",
    expected: [],
  },
  {
    name: "label-with-pipe",
    text: "[[ent_01H|left|right]]",
    expected: [{ kind: "link", text: "left|right", target: "wiki:ent_01H" }],
  },
  {
    name: "percent-encoded-target",
    text: "[[My%20Name]] and [Name](wiki:ent_01%41)",
    expected: [
      { kind: "link", text: "My%20Name", target: "wiki:My%20Name" },
      { kind: "link", text: "Name", target: "wiki:ent_01%41" },
    ],
  },
  {
    name: "strong-em",
    text: "**Bold** and *italic* stay plain",
    expected: [],
  },
  {
    name: "two-links-one-text",
    text: "[[ent_A|A]] and [B](wiki:ent_B) together",
    expected: [
      { kind: "link", text: "A", target: "wiki:ent_A" },
      { kind: "link", text: "B", target: "wiki:ent_B" },
    ],
  },
];

for (const { name, text, expected } of linkCases) {
  test(`documentSpans: ${name}`, () => {
    const links = documentSpans(text).filter((span) => span.kind === "link");
    assert.deepEqual(links, expected);
  });
}
