import type { components, FiresideClient, operations } from "@fireside/api-client";
import { responseData, fileForm } from "../../shared/api/response";
import { uploadTransport } from "../../shared/api/upload";
import { isMediaAsset, mediaPage } from "./decode";

export async function listMedia(client: FiresideClient, worldId: string, query?: operations["media_list"]["parameters"]["query"], signal?: AbortSignal) {
  return mediaPage(await responseData(client.typed.GET("/api/v1/worlds/{world_id}/media", {
    params: { path: { world_id: worldId }, query },
    signal
  })));
}

export async function uploadMedia(client: FiresideClient, worldId: string, file: File, fields: { title?: string; role?: string; license_note?: string } = {}, signal?: AbortSignal, onProgress?: (percent: number) => void) {
  const asset = await responseData(client.typed.POST("/api/v1/worlds/{world_id}/media", {
    params: { path: { world_id: worldId } },
    body: { file: file.name, ...fields },
    bodySerializer: () => fileForm(file, fields), signal,
    fetch: onProgress ? uploadTransport(onProgress) : undefined
  }));

  if (!isMediaAsset(asset)) throw new Error("Invalid media asset");

  return asset;
}

export async function updateMedia(client: FiresideClient, assetId: string, body: components["schemas"]["MediaPatch"]) {
  const asset = await responseData(client.typed.PATCH("/api/v1/media/{asset_id}", { params: { path: { asset_id: assetId } }, body }));

  if (!isMediaAsset(asset)) throw new Error("Invalid media asset");

  return asset;
}

export async function getMediaReferences(client: FiresideClient, assetId: string, signal?: AbortSignal) {
  return await responseData(client.typed.GET("/api/v1/media/{asset_id}/references", { params: { path: { asset_id: assetId } }, signal }));
}

export async function deleteMedia(client: FiresideClient, assetId: string, query?: operations["media_delete"]["parameters"]["query"]) {
  await client.typed.DELETE("/api/v1/media/{asset_id}", { params: { path: { asset_id: assetId }, query } });
}

export async function getMedia(client: FiresideClient, assetId: string, signal?: AbortSignal) {
  const asset = await responseData(client.typed.GET("/api/v1/media/{asset_id}", { params: { path: { asset_id: assetId } }, signal }));

  if (!isMediaAsset(asset)) throw new Error("Invalid media asset");

  return asset;
}
