import workspaceEditorStyles from "./workspace-editor.module.css";
import { qk } from "@/shared/api/qk";
import { listMedia, uploadMedia, useMediaAsset, mediaImageUrl } from "@/entities/media";
import type { MediaAsset } from "@fireside/api-client";
import { Banner, Button, Dialog, FilePicker, Segmented } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useClient } from "@/shared/api/client";
import { useAction } from "@/entities/mutations";
import { errorText } from "@/shared/i18n/errors";
import { ImageFrameEditor } from "./ImageFrameEditor";

interface AvatarPickerDialogProps {
  worldId: string;
  current: string | null;
  documentName: string;
  character?: boolean;
  mode?: "avatar" | "body" | "cover";
  onSelect?: (avatarId: string | null) => void;
  onPickAsset?: (asset: MediaAsset) => void;
  onClose: () => void;
}

function AvatarOption({ asset, selected, disabled, onPick }: {
  asset: MediaAsset;
  selected: boolean;
  disabled: boolean;
  onPick: () => void;
}) {
  return (
    <Button
      variant="ghost"
      className={workspaceEditorStyles["ed-avatar-option"]}
      aria-pressed={selected}
      disabled={disabled}
      onClick={onPick}
    >
      <span className={workspaceEditorStyles["ed-avatar-thumb"]}>
        <img src={mediaImageUrl(asset.key, "thumb")} alt="" loading="lazy" />
      </span>
      <span className={workspaceEditorStyles["ed-avatar-caption"]} title={asset.title}>{asset.title || "未命名图片"}</span>
    </Button>
  );
}

/** Visual image picker with direct upload and media library selection, shared by avatars, body images, and module covers. */
export function AvatarPickerDialog({
  worldId,
  current,
  documentName,
  character = false,
  mode = "avatar",
  onSelect,
  onPickAsset,
  onClose,
}: AvatarPickerDialogProps) {
  const client = useClient();
  const [frameMode, setFrameMode] = useState<"face" | "stage">(mode === "cover" ? "stage" : "face");
  const isBody = mode === "body";
  const isCover = mode === "cover";
  const currentAsset = useMediaAsset(isBody ? null : current);
  const currentImage = currentAsset.data?.image;

  const media = useQuery({
    queryKey: qk.documentAvatars(worldId),
    queryFn: () => listMedia(client, worldId, { kind: "image", limit: 100 }),
  });

  const chooseAsset = (asset: MediaAsset) => {
    onPickAsset?.(asset);
    onSelect?.(asset.id);
    onClose();
  };

  const upload = useAction(
    (file: File) => {
      const stem = file.name.replace(/\.[^.]+$/, "");

      const title = isBody
        ? stem
        : isCover
          ? (stem || (documentName.trim() ? `${documentName.trim()} 封面` : "模组封面"))
          : (documentName.trim() || stem);

      const role = isBody ? "reference" : isCover ? "cover" : "portrait";

      return uploadMedia(client, worldId, file, { title, role });
    },
    {
      invalidate: [qk.media(worldId)],
      onSuccess: (asset) => { chooseAsset(asset); },
      onError: () => true,
    },
  );

  const items = media.data?.items ?? [];
  const dialogTitle = isBody ? "插入图片" : isCover ? "选择封面" : "选择头像";
  const uploadLabel = isBody ? "上传新图片" : isCover ? "上传新封面" : "上传新头像";

  const emptyText = isBody
    ? "上传第一张图片，就能直接插入正文。"
    : isCover
      ? "画册里空着，可以直接上传一张封面图。"
      : "画册里还没有肖像，可以直接上传一张。";

  return (
    <Dialog
      open
      title={dialogTitle}
      onClose={() => { if (!upload.isPending) onClose(); }}
      footer={!isBody && current ? (
        <Button
          disabled={upload.isPending}
          onClick={() => { onSelect?.(null); onClose(); }}
        >
          {isCover ? "移除封面" : "移除头像"}
        </Button>
      ) : undefined}
    >
      <div className="ed-dialog-grid">
        {!isBody && currentAsset.data && currentImage ? (
          <div className={workspaceEditorStyles["ed-avatar-section"]}>
            <Segmented aria-label="图片取景" value={frameMode} onChange={setFrameMode}
              options={[{ value: "face", label: "头像取景" }, { value: "stage", label: "舞台取景" }]} />
            <ImageFrameEditor key={[currentAsset.data.id, frameMode, currentImage.face, JSON.stringify(currentImage.stage_frame), String(character)].join("/")} mode={frameMode} character={character} asset={currentAsset.data} image={currentImage} worldId={worldId} />
          </div>
        ) : null}
        <FilePicker
          label={uploadLabel}
          accept="image/png,image/jpeg,image/webp"
          disabled={upload.isPending}
          hint="PNG / JPG / WebP"
          onChange={(file) => { if (file) upload.mutate(file); }}
        />
        {upload.error ? <Banner tone="danger">{errorText(upload.error)}</Banner> : null}
        {items.length > 0 ? (
          <div className={workspaceEditorStyles["ed-avatar-section"]}>
            <span className={workspaceEditorStyles["ed-avatar-section-label"]}>从素材库选择</span>
            <div className={workspaceEditorStyles["ed-avatar-grid"]}>
              {items.map((asset) => (
                <AvatarOption
                  key={asset.id}
                  asset={asset}
                  selected={!isBody && asset.id === current}
                  disabled={upload.isPending}
                  onPick={() => { chooseAsset(asset); }}
                />
              ))}
            </div>
          </div>
        ) : media.isSuccess ? (
          <p className="muted" style={{ margin: 0 }}>{emptyText}</p>
        ) : null}
      </div>
    </Dialog>
  );
}
