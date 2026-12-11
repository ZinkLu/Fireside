import assert from "node:assert/strict";
import { test } from "node:test";
import { buildCoverImageSrcSet, buildModuleCardCoverImage, COVER_CARD_SIZES } from "./mediaImageFormat.ts";

const sampleImage = {
  key: "a".repeat(64),
  width: 960,
  height: 540,
  face: "face-240-32-480",
};

test("buildModuleCardCoverImage returns null when cover is absent", () => {
  assert.equal(buildModuleCardCoverImage("/api/v1", null, "雪夜客栈"), null);
  assert.equal(buildModuleCardCoverImage("/api/v1", undefined, "雪夜客栈"), null);
});

test("buildModuleCardCoverImage builds responsive WebP renditions for configured covers", () => {
  const cover = buildModuleCardCoverImage("/api/v1", sampleImage, "雪夜客栈");
  assert.deepEqual(cover, {
    src: `/api/v1/media/img/${sampleImage.key}/medium.webp`,
    srcSet: buildCoverImageSrcSet("/api/v1", sampleImage),
    sizes: COVER_CARD_SIZES,
    alt: "雪夜客栈 封面",
  });
  assert.match(cover.srcSet, /\/thumb\.webp 256w/);
  assert.match(cover.srcSet, /\/medium\.webp 1024w/);
  assert.match(cover.srcSet, /\/wide\.webp 1600w/);
});
