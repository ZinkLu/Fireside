import { test } from "node:test";
import assert from "node:assert/strict";
import { parseCard } from "./parse.ts";
import { cardStyle, resolveAssets } from "./style.ts";

const card = (content) => parseCard('<character_card version="1">' + content + "</character_card>");

test("card XML preserves literal text and supplies a remaining-fields slot when omitted", () => {
  const root = card("<section><text>A &amp; B</text></section>");
  assert.equal(root.children[0].children[0].text, "A & B");
  assert.equal(root.children.at(-1).tag, "remaining_fields");
  assert.equal(card("<stack><remaining_fields/></stack>").children.length, 1);
});

test("XML recovery, unknown vocabulary, overflows and invalid anchors fall back to native", () => {
  for (const bad of [
    '<frame><text x="99%" w="2%"/></frame>',
    '<text y="1%"/>',
    '<frame ratio="9:1"/>',
    "<frame><section/></frame>",
    '<stack dir="sideways"/>',
    '<grid cols="5"/>',
    '<section blah=""/>',
    "<FIELD/>",
    "<script/>",
    "<field/>",
    '<field key="a" key="b"/>',
    "<text><avatar/></text>",
    "<text>A & B</text>",
    "</orphan>",
    "<section>",
    "<text></text extra>",
    "<stack>".repeat(10) + "</stack>".repeat(10),
    "<text/>".repeat(160),
    "<text>" + "雪".repeat(241) + "</text>",
    '<field key="' + "雪".repeat(11000) + '"/>',
  ])
    assert.equal(card(bad), null, bad.slice(0, 80));
  assert.equal(parseCard('<character_card version="1"><text/>'), null);
  assert.equal(parseCard('<character_card version="2"/>'), null);
  assert.equal(parseCard('<!DOCTYPE x><character_card version="1"/>'), null);
  assert.ok(card('<frame ratio="1:2"><avatar x="10%" y="20%" w="90%" h="80%"/></frame>'));
});

test("unsupported CSS is dropped independently and only mapped images are emitted", () => {
  for (const bad of [
    "--x:3",
    "width:3px",
    "position:fixed",
    "background:url(https://evil.test)",
    "background:url(data:image/png;base64,x)",
    "background-image:image-set(url(asset:x) 1x)",
    "color:var(--accent)",
    "color:#fff!important",
    "margin:-1px",
    "padding:49px",
    "opacity:2",
    "font-family:Arial",
    "backdrop-filter:blur(21px)",
    "text-shadow:0 0 25px #fff",
    "box-shadow:0 0 1px 17px #fff",
    "border-top:9px solid #000",
    "grid-column:span 5",
    "font-size:9px",
    "min-height:101%",
    "letter-spacing:10px",
    "flex:var(--size)",
  ]) {
    assert.deepEqual(cardStyle(bad + ";gap:4px"), { gap: "4px" }, bad);
  }

  const style = cardStyle(
    "background:linear-gradient(0deg,#101d2b,transparent 44%),url(asset:paper) center / cover;backdrop-filter:blur(20px) brightness(0.2) saturate(2); color:color-mix(in srgb,#fff 80%,transparent)",
  );

  assert.match(style.backdropFilter, /blur/);
  assert.match(style.color, /color-mix/);
  assert.equal(resolveAssets(style, {}).background, undefined);
  const css = resolveAssets(style, { paper: "/media/img/key/medium.webp" });
  assert.match(css.background, /linear-gradient.+url\("\/media\/img\/key\/medium.webp"\)/);
  assert.doesNotMatch(css.background, /asset:/);
});
