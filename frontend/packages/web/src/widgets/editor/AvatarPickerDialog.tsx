import type { MediaAsset, Page } from "@fireside/api-client";
import { Banner, Button, Dialog, FilePicker } from "@fireside/ui";
import { useQuery } from "@tanstack/react-query";
import { useMediaAsset } from "../../entities/media";
import { useClient } from "../../shared/api/client";
import { mediaImageUrl } from "../../shared/api/mediaImage";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { FaceFrameEditor } from "./FaceFrameEditor";

interface AvatarPickerDialogProps {
  worldId: string;
  current: string | null;
  documentName: string;
  mode?: "avatar" | "body";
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
      className="ed-avatar-option"
      aria-pressed={selected}
      disabled={disabled}
      onClick={onPick}
    >
      <span className="ed-avatar-thumb">
        <img src={mediaImageUrl(asset.key, "thumb")} alt="" loading="lazy" />
      </span>
      <span className="ed-avatar-caption" title={asset.title}>{asset.title || "未命名图片"}</span>
    </Button>
  );
}

/** Visual image picker with direct upload and media library selection, shared by avatars and body images. */
export function AvatarPickerDialog({
  worldId,
  current,
  documentName,
  mode = "avatar",
  onSelect,
  onPickAsset,
  onClose,
}: AvatarPickerDialogProps) {
  const client = useClient();
  const isBody = mode === "body";
  const portrait = useMediaAsset(isBody ? null : current);
  const currentImage = portrait.data?.image;

  const media = useQuery({
    queryKey: ["media", worldId, "document-avatars"],
    queryFn: () => client.GET<Page<MediaAsset>>(`/worlds/${worldId}/media`, { query: { kind: "image", limit: 100 } }),
  });

  const chooseAsset = (asset: MediaAsset) => {
    onPickAsset?.(asset);
    onSelect?.(asset.id);
    onClose();
  };

  const upload = useAction(
    (file: File) => {
      const stem = file.name.replace(/\.[^.]+$/, "");

      return client.upload<MediaAsset>(`/worlds/${worldId}/media`, file, {
        title: isBody ? stem : (documentName.trim() || stem),
        role: isBody ? "reference" : "portrait",
      });
    },
    {
      invalidate: [["media", worldId]],
      onSuccess: (asset) => { chooseAsset(asset); },
      onError: () => true,
    },
  );

  const items = media.data?.items ?? [];

  return (
    <Dialog
      open
      title={isBody ? "插入图片" : "选择头像"}
      onClose={() => { if (!upload.isPending) onClose(); }}
      footer={!isBody && current ? (
        <Button
          disabled={upload.isPending}
          onClick={() => { onSelect?.(null); onClose(); }}
        >
          移除头像
        </Button>
      ) : undefined}
    >
      <div className="ed-dialog-grid">
        {!isBody && portrait.data && currentImage ? (
          <div className="ed-avatar-section">
            <span className="ed-avatar-section-label">头像取景</span>
            <FaceFrameEditor key={currentImage.face} asset={portrait.data} image={currentImage} worldId={worldId} />
          </div>
        ) : null}
        <FilePicker
          label={isBody ? "上传新图片" : "上传新头像"}
          accept="image/png,image/jpeg,image/webp"
          disabled={upload.isPending}
          hint="PNG / JPG / WebP"
          onChange={(file) => { if (file) upload.mutate(file); }}
        />
        {upload.error ? <Banner tone="danger">{errorText(upload.error)}</Banner> : null}
        {items.length > 0 ? (
          <div className="ed-avatar-section">
            <span className="ed-avatar-section-label">从素材库选择</span>
            <div className="ed-avatar-grid">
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
          <p className="muted" style={{ margin: 0 }}>{isBody ? "上传第一张图片，就能直接插入正文。" : "画册里还没有肖像，可以直接上传一张。"}</p>
        ) : null}
      </div>
    </Dialog>
  );
}
