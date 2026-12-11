import workspaceEditorStyles from "./workspace-editor.module.css";
import { updateMedia, mediaImageUrl, stageFrameOf } from "@/entities/media";
import type { ImageView, MediaAsset, StageFrame } from "@fireside/api-client";
import { Button } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { useClient } from "@/shared/api/client";
import { qk } from "@/shared/api/qk";
import { useAction } from "@/entities/mutations";
import { frameKey, frameStyle, moveFrame, parseFaceVariant, previewStyle, resizeFrame } from "./imageFrame";

/** The editor stage is never taller than this, so tall portraits still fit the dialog. */
const STAGE_MAX_HEIGHT = 320;

interface Drag {
  mode: "move" | "resize";
  pointerX: number;
  pointerY: number;
  start: StageFrame;
  /** Original pixels per CSS pixel of the stage. */
  scale: number;
}

export function ImageFrameEditor({ asset, image, worldId, mode, character }: {
  asset: MediaAsset; image: ImageView; worldId: string; mode: "face" | "stage"; character: boolean;
}) {
  const client = useClient();
  const qc = useQueryClient();
  const { width, height } = image;
  const square = mode === "face";
  const saved = (square ? parseFaceVariant(image.face) : stageFrameOf(image, character)) ?? { x: 0, y: 0, width, height };
  const override = square ? asset.focus : image.stage_frame;
  const [box, setBox] = useState(saved);
  const stage = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const medium = mediaImageUrl(image.key, "medium");
  const changed = box.x !== saved.x || box.y !== saved.y || box.width !== saved.width || box.height !== saved.height;

  const save = useAction((value: StageFrame | null) => {
    const body = square ? { focus: value && { x: value.x, y: value.y, s: value.width } } : { stage_frame: value };

    return updateMedia(client, asset.id, body);
  }, {
    invalidate: [qk.media(worldId), qk.playLibrary(), ["modulePreview"], ["lobby"], ["game"]],
    successText: square ? "头像取景已更新" : "舞台取景已更新",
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
    setBox(current.mode === "move" ? moveFrame(current.start, dx, dy, width, height) : resizeFrame(current.start, square ? (dx + dy) / 2 : dx, dy, width, height, square));
  };

  const end = () => { drag.current = null; };

  const nudge = (event: KeyboardEvent<HTMLElement>) => {
    const next = frameKey(box, event.key, event.shiftKey, width, height, square);

    if (!next) return;
    event.preventDefault();
    setBox(next);
  };

  const reset = () => {
    if (override) save.mutate(null);
    else setBox(saved);
  };

  return (
    <div className={workspaceEditorStyles["ed-face-editor"]}>
      <div ref={stage} className={workspaceEditorStyles["ed-face-stage"]} style={{ aspectRatio: `${String(width)} / ${String(height)}`, width: `min(100%, ${String((STAGE_MAX_HEIGHT * width) / height)}px)` }}>
        <img src={medium} alt="" draggable={false} />
        <Button
          className={workspaceEditorStyles["ed-face-box"]}
          aria-label={square ? "头像取景框" : "舞台取景框"}
          aria-description="拖动或用方向键移动，按住 Shift 再按方向键调整大小"
          style={frameStyle(box, width, height)}
          onPointerDown={(event) => { begin(event, "move"); }}
          onPointerMove={follow}
          onPointerUp={end}
          onPointerCancel={end}
          onKeyDown={nudge}
        >
          <span data-testid="editor-face-handle" className={workspaceEditorStyles["ed-face-handle"]} aria-hidden="true" onPointerDown={(event) => { begin(event, "resize"); }} />
        </Button>
      </div>
      <div className={workspaceEditorStyles["ed-face-side"]}>
        <span className={square ? workspaceEditorStyles["ed-face-preview"] : `${workspaceEditorStyles["ed-face-preview"]} ${workspaceEditorStyles["ed-stage-preview"]}`} style={square ? undefined : {
          aspectRatio: `${String(box.width)} / ${String(box.height)}`, width: `min(100%, ${String(168 * box.width / box.height)}px)`,
        }} aria-label={square ? "头像预览" : "舞台取景预览"}>
          <img src={medium} alt="" draggable={false} style={previewStyle(box, width)} />
        </span>
        {!square && <strong>{override ? "手动取景" : "自动取景"}</strong>}
        <p className={workspaceEditorStyles["ed-face-hint"]}>{square ? "拖动方框框住脸，拖右下角的圆点调整大小。小头像只显示框里的部分。" : "拖动取景框选择画面，拖右下角调整宽高。大图会使用框内的画面。"}</p>
        <div className="toolbar">
          <Button size="sm" disabled={save.isPending || (!override && !changed)} loading={save.isPending && save.variables === null} onClick={reset}>{square ? "恢复默认" : "恢复自动"}</Button>
          <Button size="sm" variant="primary" disabled={save.isPending || !changed} loading={save.isPending && save.variables !== null} onClick={() => { save.mutate(box); }}>保存取景</Button>
        </div>
      </div>
    </div>
  );
}
