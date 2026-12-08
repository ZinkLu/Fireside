import type { ImageView, StageFrame } from "@fireside/api-client";

export const COVER_CARD_SIZES = "(max-width: 640px) 100vw, (max-width: 1024px) 50vw, 360px";

/** Build the content-addressed WebP rendition URL for an image key and variant name. */
export function buildMediaImageUrl(base: string, key: string, variant: string): string {
  return `${base}/media/img/${encodeURIComponent(key)}/${encodeURIComponent(variant)}.webp`;
}

export function stageVariant(frame: StageFrame | null | undefined): string {
  return frame ? `stage-${String(frame.x)}-${String(frame.y)}-${String(frame.width)}-${String(frame.height)}` : "medium";
}

/** Responsive srcset for adventure cover cards (thumb 256px / medium 1024px / wide 1600px). */
export function buildCoverImageSrcSet(base: string, image: ImageView): string {
  return `${buildMediaImageUrl(base, image.key, "thumb")} 256w, ${buildMediaImageUrl(base, image.key, "medium")} 1024w, ${buildMediaImageUrl(base, image.key, "wide")} 1600w`;
}

/** Build responsive ModuleCard cover image props from a projected ImageView. */
export function buildModuleCardCoverImage(
  base: string,
  image: ImageView | null | undefined,
  title: string,
): { src: string; srcSet?: string; sizes: string; alt: string } | null {
  if (!image) return null;

  return {
    src: buildMediaImageUrl(base, image.key, stageVariant(image.stage_frame)),
    srcSet: image.stage_frame ? undefined : buildCoverImageSrcSet(base, image),
    sizes: COVER_CARD_SIZES,
    alt: `${title} 封面`,
  };
}
