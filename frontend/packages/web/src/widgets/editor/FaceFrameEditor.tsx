import type { ImageView, MediaAsset } from "@fireside/api-client";
import { Button } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { useClient } from "../../shared/api/client";
import { mediaImageUrl } from "../../shared/api/mediaImage";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { faceBoxFrame, faceBoxKey, faceBoxPreview, moveFaceBox, parseFaceVariant, resizeFaceBox, sameFaceBox, type FaceBox } from "./faceBox";

/** The editor stage is never taller than this, so tall portraits still fit the dialog. */
const STAGE_MAX_HEIGHT = 320;

interface Drag {
  mode: "move" | "resize";
  pointerX: number;
  pointerY: number;
  start: FaceBox;
  /** Original pixels per CSS pixel of the stage. */
  scale: number;
}

/**
 * Drag a square over the portrait to choose the part that small avatars show.
 *
 * Render it with key={image.face} so that a saved box resets the draft.
 */
export function FaceFrameEditor({ asset, image, worldId }: { asset: MediaAsset; image: ImageView; worldId: string }) {
  const client = useClient();
  const qc = useQueryClient();
  const { width, height } = image;
  const saved = parseFaceVariant(image.face) ?? { x: 0, y: 0, s: Math.min(width, height) };
  const [box, setBox] = useState<FaceBox>(saved);
  const stage = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const medium = mediaImageUrl(image.key, "medium");
  const changed = !sameFaceBox(box, saved);

  const save = useAction((focus: FaceBox | null) => client.PATCH<MediaAsset>(`/media/${asset.id}`, { body: { focus } }), {
    invalidate: [qk.media(worldId)],
    successText: (next) => next.focus ? "头像取景已保存" : "已恢复默认取景",
    onSuccess: (next) => { qc.setQueryData(qk.mediaAsset(next.id), next); },
  });

  const begin = (event: PointerEvent<HTMLElement>, mode: Drag["mode"]) => {
    const rect = stage.current?.getBoundingClientRect();

    if (!rect?.width || save.isPending) return;
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { mode, pointerX: event.clientX, pointerY: event.clientY, start: box, scale: width / rect.width };
  };

  const follow = (event: PointerEvent<HTMLElement>) => {
    const current = drag.current;

    if (!current) return;
    const dx = (event.clientX - current.pointerX) * current.scale;
    const dy = (event.clientY - current.pointerY) * current.scale;
    setBox(current.mode === "move" ? moveFaceBox(current.start, dx, dy, width, height) : resizeFaceBox(current.start, (dx + dy) / 2, width, height));
  };

  const end = () => { drag.current = null; };

  const nudge = (event: KeyboardEvent<HTMLElement>) => {
    const next = faceBoxKey(box, event.key, event.shiftKey, width, height);

    if (!next) return;
    event.preventDefault();
    setBox(next);
  };

  const reset = () => {
    if (asset.focus) save.mutate(null);
    else setBox(saved);
  };

  return (
    <div className="ed-face-editor">
      <div ref={stage} className="ed-face-stage" style={{ aspectRatio: `${String(width)} / ${String(height)}`, width: `min(100%, ${String((STAGE_MAX_HEIGHT * width) / height)}px)` }}>
        <img src={medium} alt="" draggable={false} />
        <Button
          className="ed-face-box"
          aria-label="头像取景框"
          aria-description="拖动或用方向键移动；按住 Shift 再按方向键调整大小"
          style={faceBoxFrame(box, width, height)}
          onPointerDown={(event) => { begin(event, "move"); }}
          onPointerMove={follow}
          onPointerUp={end}
          onPointerCancel={end}
          onKeyDown={nudge}
        >
          <span className="ed-face-handle" aria-hidden="true" onPointerDown={(event) => { begin(event, "resize"); }} />
        </Button>
      </div>
      <div className="ed-face-side">
        <span className="ed-face-preview" aria-hidden="true">
          <img src={medium} alt="" draggable={false} style={faceBoxPreview(box, width)} />
        </span>
        <p className="ed-face-hint">拖动方框框住脸，拖右下角的圆点调整大小。小头像只显示框里的部分。</p>
        <div className="toolbar">
          <Button size="sm" disabled={!asset.focus && !changed} loading={save.isPending && save.variables === null} onClick={reset}>恢复默认</Button>
          <Button size="sm" variant="primary" disabled={!changed} loading={save.isPending && save.variables !== null} onClick={() => { save.mutate(box); }}>保存取景</Button>
        </div>
      </div>
    </div>
  );
}
