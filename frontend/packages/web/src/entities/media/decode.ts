import type { MediaAsset, operations, Page } from "@fireside/api-client";
import { isJsonObject, isString } from "@fireside/domain/json";

/** Media endpoints expose an open JSON object. Check its discriminator and identity at the boundary. */
export function isMediaAsset(value: unknown): value is MediaAsset {
  return isJsonObject(value) && typeof value.id === "string" && (value.kind === "image" || value.kind === "audio")
    && typeof value.title === "string" && typeof value.mime === "string" && typeof value.size_bytes === "number"
    && Array.isArray(value.tags) && value.tags.every(isString) && isJsonObject(value.provenance);
}

type MediaListResponse = operations["media_list"]["responses"][200]["content"]["application/json"];

export function mediaPage(value: MediaListResponse): Page<MediaAsset> {
  if (!Array.isArray(value.items) || !value.items.every(isMediaAsset)) throw new Error("Invalid media page");

  return { items: value.items, next_cursor: isString(value.next_cursor) ? value.next_cursor : null };
}
