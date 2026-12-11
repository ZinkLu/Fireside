import assert from "node:assert/strict";
import { test } from "node:test";
import { getSchema } from "@tiptap/core";
import { createDocumentMarkdown, documentExtensions, documentFromMarkdown, documentNeedsSource, shouldParsePastedMarkdown } from "./documentMarkdown.ts";

test("rich documents preserve headings, marks, nested lists, quotations and code through Markdown", () => {
  const manager = createDocumentMarkdown();
  const original = "# Greyport\n\nA **secret**, a *story*, and some `code`.\n\n- Harbor\n  - Lighthouse\n- City\n\n1. Arrive\n2. Explore\n\n> Quote\n\n```ts\nconst text = '<script>';\n```\n\n---";
  const parsed = manager.parse(original);
  const saved = manager.serialize(parsed);
  assert.deepEqual(manager.parse(saved), parsed);
  assert.equal(documentNeedsSource(original), false);
});

test("both document syntaxes and explicit labels round-trip without changing identity", () => {
  const manager = createDocumentMarkdown();
  const original = "[[Greyport]], [[Greyport|Home]], [Greyport](wiki:ent_harbor), [Notes](https://example.com).";
  const parsed = manager.parse(original);
  assert.equal(manager.serialize(parsed), original);
  assert.deepEqual(manager.parse(manager.serialize(parsed)), parsed);
});

test("wiki names and labels retain literal symbols without HTML encoding or Markdown escapes", () => {
  const manager = createDocumentMarkdown();

  for (const original of [
    "[[AT&T]]", "[[A|A & B]]", "[[A&B|A < B > C]]", "[[A&B|_star_*~ `code` \\\\ [label | end]]",
    "[[A&lt;B]]", "[[A|A &amp; B]]", "[[under_score]]", "[[a*b|*label*]]",
  ]) {
    const parsed = manager.parse(original);
    const saved = manager.serialize(parsed);
    assert.equal(saved, original);
    assert.deepEqual(manager.parse(saved), parsed);
  }
});

test("ordinary prose matches the existing reader's literal entity and punctuation semantics", () => {
  const manager = createDocumentMarkdown();

  for (const original of [
    "A & B", "2 < 3 > 1", "A &amp; B &lt; C", "under_score and \\_literal\\_ and ~~literal~~",
    "plain | pipe", "literal \\[brackets\\] and \\\\ slash", "FIRESIDELITERAL38Z & text",
    "[A & B](https://example.com/a_b?a=1&b=2)", "`A &amp; B _foo_`", "~~~txt\nA &amp; B _foo_\n~~~",
  ]) {
    const parsed = manager.parse(original);
    const saved = manager.serialize(parsed);
    assert.deepEqual(manager.parse(saved), parsed);

    if (!original.startsWith("~~~")) assert.equal(saved, original);
  }
});

test("imported Markdown supports underscore italics, bold, combined emphasis and dividers", () => {
  const manager = createDocumentMarkdown();
  const parsed = manager.parse("_**Surprise.**_ A _story_, __bold__, （_斜体_）, _[[Harbor]]_, and under_score.\n\n___");
  const inline = parsed.content[0].content;
  assert.deepEqual(inline[0], { type: "text", text: "Surprise.", marks: [{ type: "bold" }, { type: "italic" }] });
  assert.deepEqual(inline[2], { type: "text", text: "story", marks: [{ type: "italic" }] });
  assert.deepEqual(inline[4], { type: "text", text: "bold", marks: [{ type: "bold" }] });
  assert.deepEqual(inline[6], { type: "text", text: "斜体", marks: [{ type: "italic" }] });
  assert.equal(inline[8].type, "wikiReference");
  assert.deepEqual(inline[8].marks, [{ type: "italic" }]);
  assert.equal(inline[9].text, ", and under_score.");
  assert.equal(parsed.content[1].type, "horizontalRule");
  const saved = manager.serialize(parsed);
  assert.deepEqual(manager.parse(saved), parsed);
  assert.match(saved, /under_score/);
  assert.match(saved, /\*\[\[Harbor\]\]\*/);
});

test("tables keep all cells and alignment after an unrelated edit", () => {
  const manager = createDocumentMarkdown();
  const parsed = manager.parse("| Location | Population |\n| :--- | ---: |\n| [[Greyport]] | 100 |\n\nFollowing paragraph");
  const saved = manager.serialize(parsed);
  assert.deepEqual(manager.parse(saved), parsed);
  assert.match(saved, /\[\[Greyport\]\]/);
  assert.match(saved, /100/);
});

test("unsupported embedded content needs a lossless source block", () => {
  for (const content of [
    "<script>alert('x')</script>", "Keep <!-- private anchor --> text",
    "![Map](map.png)", "- [x] Found", "[Reference]: https://example.com",
  ]) assert.equal(documentNeedsSource(content), true, content);

  for (const content of ["Plain text", "Inline `<!-- code -->`", "```\n<img src='x'>\n```", "\\[text\\]"]) {
    assert.equal(documentNeedsSource(content), false, content);
  }
});

test("one unsupported block does not prevent editing the surrounding rich document", () => {
  const manager = createDocumentMarkdown();

  for (const block of ["![Map](map.png)", "<aside>Preserve original HTML</aside>", "- [x] Found\n- [ ] Not found"]) {
    const source = `# Greyport\n\nAn **introduction** to [[Lighthouse]].\n\n${block}\n\nAn *editable* final paragraph.`;
    const parsed = documentFromMarkdown(source);
    assert.deepEqual(parsed.content.map(node => node.type), ["heading", "paragraph", "sourceBlock", "paragraph"]);
    assert.equal(parsed.content[2].attrs.markdown, block);
    assert.equal(manager.serialize(parsed), source);
    getSchema(documentExtensions()).nodeFromJSON(parsed).check();
  }
});

test("nonlocal reference definitions remain together without losing a distant link", () => {
  const source = "Opening [notes][source]\n\nEnding\n\n[source]: https://example.com";
  assert.equal(documentFromMarkdown(source).content[0].attrs.markdown, source);
});

test("modern JSON literals stay literal and empty code blocks are valid editor nodes", () => {
  const literal = { type: "doc", content: [{ type: "paragraph", content: [{ type: "text", text: "{{key: literal text}}" }] }] };
  assert.equal(createDocumentMarkdown().serialize(literal), "{{key: literal text}}");
  getSchema(documentExtensions()).nodeFromJSON(documentFromMarkdown("```\n\n```")).check();
});

test("bold document links preserve both their reference and enclosing mark after another paragraph changes", () => {
  const markdown = "**[[Harbor|Old harbor]]**\n\nFog";
  const parsed = documentFromMarkdown(markdown);
  parsed.content[1].content[0].text += " rises";
  assert.equal(createDocumentMarkdown().serialize(parsed), markdown + " rises");
});

test("Obsidian path document links display their leaf name and serialize cleanly with or without custom labels", () => {
  const manager = createDocumentMarkdown();
  const parsed = manager.parse("See [[Chapter 1/Map]] and [[Chapter 2/Map|South]].");
  const refs = parsed.content[0].content.filter((node) => node.type === "wikiReference");
  assert.equal(refs[0].attrs.target, "Chapter 1/Map");
  assert.equal(refs[0].content[0].text, "Map");
  assert.equal(refs[1].attrs.target, "Chapter 2/Map");
  assert.equal(refs[1].content[0].text, "South");
  assert.equal(manager.serialize(parsed), "See [[Chapter 1/Map]] and [[Chapter 2/Map|South]].");
});

test("shouldParsePastedMarkdown detects Markdown syntax while ignoring ordinary prose", () => {
  for (const sample of [
    "# Heading",
    "See **bold** text",
    "A _story_ note",
    "- First\n- Second",
    "> Quote",
    "Visit [[Harbor]]",
    "[Link](https://example.com)",
    "| A | B |\n| - | - |\n| 1 | 2 |",
    "```ts\nconst x = 1;\n```",
  ]) assert.equal(shouldParsePastedMarkdown(sample), true, sample);

  for (const plain of [
    "Ordinary sentence with under_score and 2 * 3 = 6.",
    "https://example.com/a_b?x=1",
    "只是普通的一段话，没有任何格式。",
    "   ",
  ]) assert.equal(shouldParsePastedMarkdown(plain), false, plain);
});
