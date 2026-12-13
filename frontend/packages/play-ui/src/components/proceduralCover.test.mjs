import assert from "node:assert/strict";
import { test } from "node:test";
import { MODULE_THEME_PRESETS, moduleThemeVariables } from "@fireside/theme";
import { proceduralCoverVariables, shouldShowCoverImage } from "./proceduralCover.ts";

test("cover geometry is deterministic and distinguishes titles", () => {
  assert.deepEqual(proceduralCoverVariables("module-a"), proceduralCoverVariables("module-a"));
  assert.notDeepEqual(proceduralCoverVariables("module-a"), proceduralCoverVariables("module-b"));
});

test("five-theme procedural cover color snapshots follow ThemeScope", () => {
  const snapshots = MODULE_THEME_PRESETS.map((theme) => {
    const style = proceduralCoverVariables("春风亭·雪夜刀", moduleThemeVariables(theme));

    return {
      id: theme.id,
      accent: style["--cover-accent"],
      fire: style["--cover-fire"],
      ground: style["--cover-ground"],
      panel: style["--cover-panel"],
      weight: style["--cover-weight"],
      angle: style["--cover-angle"],
      fireX: style["--cover-fire-x"],
    };
  });

  assert.deepEqual(snapshots, [
    {
      id: "fireside",
      accent: "#e8a45c",
      fire: "#f27c38",
      ground: "#09090b",
      panel: "#16171c",
      weight: "12%",
      angle: "135deg",
      fireX: "73%",
    },
    {
      id: "cyberpunk-red",
      accent: "#ee6b6e",
      fire: "#49b6d6",
      ground: "#08090c",
      panel: "#14171f",
      weight: "12%",
      angle: "135deg",
      fireX: "73%",
    },
    {
      id: "zero-hour",
      accent: "#6ec2e4",
      fire: "#708ee8",
      ground: "#07090d",
      panel: "#121821",
      weight: "12%",
      angle: "135deg",
      fireX: "73%",
    },
    {
      id: "spring-pavilion",
      accent: "#72ccb9",
      fire: "#dfb469",
      ground: "#070a0a",
      panel: "#121918",
      weight: "12%",
      angle: "135deg",
      fireX: "73%",
    },
    {
      id: "velvet-opera",
      accent: "#e5bc73",
      fire: "#c95472",
      ground: "#0a080b",
      panel: "#18131b",
      weight: "12%",
      angle: "135deg",
      fireX: "73%",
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
