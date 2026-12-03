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
  onSelect: (avatarId: string | null) => void;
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

/** Visual portrait picker with direct upload and media library selection. */
export function AvatarPickerDialog({ worldId, current, documentName, onSelect, onClose }: AvatarPickerDialogProps) {
  const client = useClient();
  const portrait = useMediaAsset(current);
  const currentImage = portrait.data?.image;

  const media = useQuery({
    queryKey: ["media", worldId, "document-avatars"],
    queryFn: () => client.GET<Page<MediaAsset>>(`/worlds/${worldId}/media`, { query: { kind: "image", limit: 100 } }),
  });

  const upload = useAction(
    (file: File) => client.upload<MediaAsset>(`/worlds/${worldId}/media`, file, {
      title: documentName.trim() || file.name.replace(/\.[^.]+$/, ""),
      role: "portrait",
    }),
    {
      invalidate: [["media", worldId]],
      onSuccess: (asset) => {
        onSelect(asset.id);
        onClose();
      },
      onError: () => true,
    },
  );

  const items = media.data?.items ?? [];

  return (
    <Dialog
      open
      title="选择头像"
      onClose={() => { if (!upload.isPending) onClose(); }}
      footer={current ? (
        <Button
          disabled={upload.isPending}
          onClick={() => { onSelect(null); onClose(); }}
        >
          移除头像
        </Button>
      ) : undefined}
    >
      <div className="ed-dialog-grid">
        {portrait.data && currentImage ? (
          <div className="ed-avatar-section">
            <span className="ed-avatar-section-label">头像取景</span>
            <FaceFrameEditor key={currentImage.face} asset={portrait.data} image={currentImage} worldId={worldId} />
          </div>
        ) : null}
        <FilePicker
          label="上传新头像"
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
                  selected={asset.id === current}
                  disabled={upload.isPending}
                  onPick={() => { onSelect(asset.id); onClose(); }}
                />
              ))}
            </div>
          </div>
        ) : media.isSuccess ? (
          <p className="muted" style={{ margin: 0 }}>画册里还没有肖像，可以直接上传一张。</p>
        ) : null}
      </div>
    </Dialog>
  );
}
