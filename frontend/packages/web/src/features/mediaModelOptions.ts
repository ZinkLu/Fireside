import type { MediaPurpose } from "@fireside/api-client";

const capabilities: Record<MediaPurpose, string[]> = {
  portrait: ["text_to_image"], scene: ["text_to_image"], cover: ["text_to_image"],
  bgm: ["text_to_music"], ambience: ["text_to_music", "text_to_sfx"],
  sfx: ["text_to_sfx"], voice: ["text_to_speech"],
};

export function supportsMediaPurpose(model: { modality: string; capabilities?: string[] }, purpose: MediaPurpose): boolean {
  const modality = ["portrait", "scene", "cover"].includes(purpose) ? "image" : "audio";
  return model.modality === modality && (!model.capabilities?.length || capabilities[purpose].some((cap) => model.capabilities?.includes(cap)));
}
