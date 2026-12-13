import { uploadMedia, useMediaImages, toDocumentImageAsset } from "@/entities/media";
import { type Entity, type ImageView, type MediaAsset } from "@fireside/api-client";
import { isString, parseBodyImageBlock } from "@fireside/domain";
import { insertBodyImageBlock, type DocumentEditorInstance, type DocumentImageTools } from "@fireside/editor";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef, useState } from "react";
import { useClient } from "@/shared/api/client";
import { qk } from "@/shared/api/qk";
import { trackEditorPosition } from "./workspacePosition";


export function useEntityBodyImages(entity: Entity) {
  const client = useClient();
  const qc = useQueryClient();
  const bodyEditorRef = useRef<DocumentEditorInstance | null>(null);
  const [liveAssetIds, setLiveAssetIds] = useState<string[]>([]);
  const [localImages, setLocalImages] = useState<ReadonlyMap<string, ImageView>>(() => new Map());
  const [insertImageOpen, setInsertImageOpen] = useState(false);

  const trackPosition = useMemo(() => trackEditorPosition(entity.container_id, entity.id), [entity.container_id, entity.id]);

  const onEditorMount = useCallback((instance: DocumentEditorInstance) => {
    bodyEditorRef.current = instance;
    const stopTracking = trackPosition(instance);

    const syncAssets = () => {
      const ids = new Set<string>();
      instance.state.doc.descendants((node) => {
        if (node.type.name !== "sourceBlock") return;
        const raw: unknown = node.attrs.markdown;
        const parsed = isString(raw) ? parseBodyImageBlock(raw) : null;

        if (parsed) ids.add(parsed.assetId);
      });
      const nextIds = [...ids];
      setLiveAssetIds((prev) => (prev.length === nextIds.length && prev.every((v, idx) => v === nextIds[idx]) ? prev : nextIds));
    };

    syncAssets();
    instance.on("update", syncAssets);

    return () => {
      instance.off("update", syncAssets);
      bodyEditorRef.current = null;
      stopTracking?.();
    };
  }, [trackPosition]);

  const missingBodyAssetIds = useMemo(
    () => liveAssetIds.filter((id) => !Object.hasOwn(entity.images ?? {}, id) && !localImages.has(id)),
    [liveAssetIds, entity.images, localImages],
  );

  const resolvedMissingImages = useMediaImages(missingBodyAssetIds);

  const uploadBodyImage = useCallback(async (file: File) => {
    const stem = file.name.replace(/\.[^.]+$/, "");

    try {
      const asset = await uploadMedia(client, entity.container_id, file, {
        title: stem,
        role: "reference",
      });

      await qc.invalidateQueries({ queryKey: qk.media(entity.container_id) });

      if (asset.image) {
        const view = asset.image;
        setLocalImages((prev) => new Map(prev).set(asset.id, view));
      }

      return { assetId: asset.id, alt: asset.title || stem };
    } catch {
      return null;
    }
  }, [client, entity.container_id, qc]);

  const imageTools = useMemo<DocumentImageTools>(() => ({
    resolve: (assetId: string) => {
      const fromEntity = entity.images && Object.hasOwn(entity.images, assetId) ? entity.images[assetId] : undefined;

      return toDocumentImageAsset(localImages.get(assetId) ?? fromEntity ?? resolvedMissingImages.get(assetId));
    },
    onPickImage: () => { setInsertImageOpen(true); },
    onUploadFile: uploadBodyImage,
  }), [entity.images, localImages, resolvedMissingImages, uploadBodyImage]);

  const pickBodyAsset = (asset: MediaAsset) => {
    if (asset.image) {
      const view = asset.image;
      setLocalImages((prev) => new Map(prev).set(asset.id, view));
    }

    if (bodyEditorRef.current && !bodyEditorRef.current.isDestroyed) {
      insertBodyImageBlock(bodyEditorRef.current, asset.id, asset.title);
    }
  };

  return { imageTools, onEditorMount, insertImageOpen, setInsertImageOpen, pickBodyAsset };
}
