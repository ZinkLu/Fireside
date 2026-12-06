import assert from "node:assert/strict";
import { test } from "node:test";
import { MODULE_THEME_PRESETS, moduleThemeVariables } from "../../../theme/src/index.ts";
import { proceduralCoverVariables, sealInitial, shouldShowCoverImage } from "./proceduralCover.ts";

test("procedural seal falls back to the first Unicode letter or number", () => {
  assert.equal(sealInitial("春风亭·雪夜刀"), "春");
  assert.equal(sealInitial("  「沉钟礼拜堂」"), "沉");
  assert.equal(sealInitial("𐀀冒险"), "𐀀");
  assert.equal(sealInitial("…"), "·");
  assert.equal(sealInitial(""), "·");
});

test("cover geometry is deterministic and distinguishes titles", () => {
  assert.deepEqual(proceduralCoverVariables("module-a"), proceduralCoverVariables("module-a"));
  assert.notDeepEqual(proceduralCoverVariables("module-a"), proceduralCoverVariables("module-b"));
});

test("five-theme procedural cover color snapshots follow ThemeScope", () => {
  const snapshots = MODULE_THEME_PRESETS.map((theme) => {
    const style = proceduralCoverVariables("春风亭·雪夜刀", moduleThemeVariables(theme));

    return {
      id: theme.id,
      accent: style["--gap-t-cover-accent"],
      fire: style["--gap-t-cover-fire"],
      ground: style["--gap-t-cover-ground"],
      panel: style["--gap-t-cover-panel"],
      sealInk: style["--gap-t-cover-seal-ink"],
      weight: style["--gap-t-cover-weight"],
      angle: style["--gap-t-cover-angle"],
      fireX: style["--gap-t-cover-fire-x"],
      sealTurn: style["--gap-t-seal-turn"],
    };
  });

  assert.deepEqual(snapshots, [
    {
      id: "fireside",
      accent: "#e8a45c",
      fire: "#f27c38",
      ground: "#090807",
      panel: "#14110f",
      sealInk: "#181008",
      weight: "16%",
      angle: "135deg",
      fireX: "73%",
      sealTurn: "-1deg",
    },
    {
      id: "cyberpunk-red",
      accent: "#ee6b6e",
      fire: "#49b6d6",
      ground: "#070809",
      panel: "#111317",
      sealInk: "#180a0b",
      weight: "16%",
      angle: "135deg",
      fireX: "73%",
      sealTurn: "-1deg",
    },
    {
      id: "zero-hour",
      accent: "#6ec2e4",
      fire: "#708ee8",
      ground: "#06080b",
      panel: "#0f151d",
      sealInk: "#08141a",
      weight: "16%",
      angle: "135deg",
      fireX: "73%",
      sealTurn: "-1deg",
    },
    {
      id: "spring-pavilion",
      accent: "#72ccb9",
      fire: "#dfb469",
      ground: "#060908",
      panel: "#0e1514",
      sealInk: "#081714",
      weight: "16%",
      angle: "135deg",
      fireX: "73%",
      sealTurn: "-1deg",
    },
    {
      id: "velvet-opera",
      accent: "#e5bc73",
      fire: "#c95472",
      ground: "#0a0709",
      panel: "#171015",
      sealInk: "#1a1207",
      weight: "16%",
      angle: "135deg",
      fireX: "73%",
      sealTurn: "-1deg",
    },
  ]);
});

test("shouldShowCoverImage falls back to procedural cover when absent or failed, and recovers on a new src", () => {
  assert.equal(shouldShowCoverImage(null, null), false);
  assert.equal(shouldShowCoverImage(undefined, null), false);
  assert.equal(shouldShowCoverImage({ src: "" }, null), false);
  assert.equal(shouldShowCoverImage({ src: "/api/v1/media/img/a/medium.webp" }, null), true);
  assert.equal(shouldShowCoverImage({ src: "/api/v1/media/img/a/medium.webp" }, "/api/v1/media/img/a/medium.webp"), false);
  assert.equal(shouldShowCoverImage({ src: "/api/v1/media/img/b/medium.webp" }, "/api/v1/media/img/a/medium.webp"), true);
});
