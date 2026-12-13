import type { ImageView } from "@fireside/api-client";
import type { DocumentImageAsset } from "@fireside/editor";
import { apiBase } from "@/shared/api/client";
import { buildMediaImageUrl, buildModuleCardCoverImage, stageVariant } from "./mediaImageFormat";

/**
 * Build the address of an image rendition from the image key and a variant name.
 *
 * Variants are thumb (256 px), medium (1024 px), wide (1600 px), and coordinate-addressed face and stage crops.
 * Renditions are public, immutable WebP files addressed by content, so a plain img element can load and cache
 * them. This is the only place that knows where they are served, so moving images to a CDN changes only this.
 */
export function mediaImageUrl(key: string, variant: string): string {
  return buildMediaImageUrl(apiBase, key, variant);
}

/** The square face crop that small avatars show. */
export function faceImageUrl(image: ImageView): string {
  return mediaImageUrl(image.key, image.face);
}

/** A manual composition applies everywhere; only character art uses an automatic half portrait. */
export function stageFrameOf(image: ImageView, character: boolean) {
  return image.stage_frame ?? (character ? image.portrait_frame : null);
}

export function stageImageUrl(image: ImageView, character: boolean) {
  const box = stageFrameOf(image, character);

  return mediaImageUrl(image.key, stageVariant(box));
}

/** Responsive srcset for full-column scene backdrops (medium 1024px / wide 1600px). */
export function backdropSrcSet(image: ImageView): string | undefined {
  if (image.stage_frame) return undefined;

  return `${mediaImageUrl(image.key, "medium")} 1024w, ${mediaImageUrl(image.key, "wide")} 1600w`;
}

/** Responsive srcset for document body illustrations (thumb 256px / medium 1024px). */
export function bodyImageSrcSet(image: ImageView): string {
  return `${mediaImageUrl(image.key, "thumb")} 256w, ${mediaImageUrl(image.key, "medium")} 1024w`;
}

/** Build responsive ModuleCard cover image props from a projected ImageView. */
export function toModuleCardCoverImage(
  image: ImageView | null | undefined,
  title: string,
) {
  return buildModuleCardCoverImage(apiBase, image, title);
}

/** Convert a viewer-scoped ImageView to the editor's image asset descriptor. */
export function toDocumentImageAsset(image: ImageView | null | undefined): DocumentImageAsset | null {
  if (!image) return null;

  return {
    src: mediaImageUrl(image.key, "medium"),
    srcSet: bodyImageSrcSet(image),
    width: image.width,
    height: image.height,
  };
}

/** Build a scoped body-image resolver backed by an API response's `images` dictionary. */
export function scopedImageResolver(
  images: Readonly<Record<string, ImageView>> | undefined,
): (assetId: string) => DocumentImageAsset | null {
  return (assetId: string) => toDocumentImageAsset(images?.[assetId]);
}

/** Look up a viewer-projected table image by document ID or dispatched media asset ID. */
export function tableImageOf(
  images: Readonly<Record<string, ImageView>> | undefined,
  key: string | null | undefined,
): ImageView | null {
  if (!images || !key) return null;

  return images[key] ?? null;
}
