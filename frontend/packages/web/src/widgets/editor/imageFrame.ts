import type { StageFrame } from "@fireside/api-client";

/** All editor geometry uses pixels of the original, including the square avatar. */
export function parseFaceVariant(face: string): StageFrame | null {
  const match = /^face-(\d+)-(\d+)-(\d+)$/.exec(face);

  return match ? { x: Number(match[1]), y: Number(match[2]), width: Number(match[3]), height: Number(match[3]) } : null;
}

const clamp = (n: number, min: number, max: number) => Math.round(Math.min(max, Math.max(min, n)));

export function moveFrame(box: StageFrame, dx: number, dy: number, width: number, height: number): StageFrame {
  return { ...box, x: clamp(box.x + dx, 0, width - box.width), y: clamp(box.y + dy, 0, height - box.height) };
}

export function resizeFrame(box: StageFrame, dx: number, dy: number, width: number, height: number, square: boolean): StageFrame {
  const maxWidth = width - box.x;
  const maxHeight = height - box.y;
  const side = clamp(box.width + dx, 32, Math.min(maxWidth, maxHeight));

  return { ...box, width: square ? side : clamp(box.width + dx, 32, maxWidth), height: square ? side : clamp(box.height + dy, 32, maxHeight) };
}

export function frameKey(box: StageFrame, key: string, shift: boolean, width: number, height: number, square: boolean): StageFrame | null {
  const step = Math.max(1, Math.round(Math.min(width, height) / 50));
  const dx = key === "ArrowLeft" ? -step : key === "ArrowRight" ? step : 0;
  const dy = key === "ArrowUp" ? -step : key === "ArrowDown" ? step : 0;

  if (!dx && !dy) return null;

  return shift ? resizeFrame(box, square ? dx + dy : dx, dy, width, height, square) : moveFrame(box, dx, dy, width, height);
}

const percent = (value: number, of: number) => `${String((value / of) * 100)}%`;

export function frameStyle(box: StageFrame, width: number, height: number) {
  return { left: percent(box.x, width), top: percent(box.y, height), width: percent(box.width, width), height: percent(box.height, height) };
}

export function previewStyle(box: StageFrame, width: number) {
  return { width: percent(width, box.width), left: percent(-box.x, box.width), top: percent(-box.y, box.height) };
}
