import type { ImageView } from "@fireside/api-client";
import { apiBase } from "./client";

/**
 * Build the address of an image rendition from the image key and a variant name.
 *
 * Variants are thumb (256 px), medium (1024 px), wide (1600 px) and the face variant that ImageView.face names.
 * Renditions are public, immutable WebP files addressed by content, so a plain img element can load and cache
 * them. This is the only place that knows where they are served, so moving images to a CDN changes only this.
 */
export function mediaImageUrl(key: string, variant: string): string {
  return `${apiBase}/media/img/${encodeURIComponent(key)}/${encodeURIComponent(variant)}.webp`;
}

/** The square face crop that small avatars show. */
export function faceImageUrl(image: ImageView): string {
  return mediaImageUrl(image.key, image.face);
}
