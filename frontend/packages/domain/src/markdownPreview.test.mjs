import test from "node:test";
import assert from "node:assert/strict";
import { markdownPreview } from "./references.ts";

test("library previews read as prose across blocks, formatting and document links", () => {
  const source = "# North Port\n\n**Fog** covers [[ent_harbor|the harbor]]. Take the [route](https://example.com/routes) home.\n\n> The watchman says *look ahead*.\n\n- The lighthouse is lit\n1. Ships remain in port";
  assert.equal(markdownPreview(source), "North Port Fog covers the harbor. Take the route home. The watchman says look ahead. The lighthouse is lit Ships remain in port");
});

test("library previews preserve literal symbols inside inline and fenced code", () => {
  const source = "`**Keep** [[Literal]]`\n\n```markdown\n# Literal heading\n- Literal list\n```\n\n~~~\n**Still literal**\n~~~\n\n## Regular heading";
  assert.equal(markdownPreview(source), "**Keep** [[Literal]] # Literal heading - Literal list **Still literal** Regular heading");
});

test("library previews keep visible link captions, escaped symbols and readable image labels", () => {
  assert.equal(markdownPreview("\\*No emphasis\\* \\_literal\\_ _Italic_ __Bold__ _**Both**_ under_score [**Wharf**](wiki:ent_port) ![Harbor view](https://example.com/cover.jpg)"), "*No emphasis* _literal_ Italic Bold Both under_score Wharf Harbor view");
});

test("empty formatting and comments do not create a description", () => {
  assert.equal(markdownPreview(" \n<!-- Internal anchor -->\n\n---\n\n***\n\n"), "");
});
