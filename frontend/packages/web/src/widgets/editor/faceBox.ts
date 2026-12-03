/** A square face box in the pixels of the stored original, as the server stores and names it. */
export interface FaceBox {
  x: number;
  y: number;
  s: number;
}

const FACE_VARIANT = /^face-(\d+)-(\d+)-(\d+)$/;

/** Read the box out of a face variant name such as face-384-122-768. */
export function parseFaceVariant(face: string): FaceBox | null {
  const match = FACE_VARIANT.exec(face);

  if (!match) return null;

  return { x: Number(match[1]), y: Number(match[2]), s: Number(match[3]) };
}

/** The smallest side the editor offers, unless the image itself is smaller. */
export function minFaceSide(width: number, height: number): number {
  return Math.max(1, Math.min(32, width, height));
}

const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), high);

/** Move the box in whole pixels, keeping its size and keeping it inside the image. */
export function moveFaceBox(box: FaceBox, dx: number, dy: number, width: number, height: number): FaceBox {
  return {
    x: Math.round(clamp(box.x + dx, 0, width - box.s)),
    y: Math.round(clamp(box.y + dy, 0, height - box.s)),
    s: box.s,
  };
}

/** Grow or shrink the box from its top-left corner, keeping it square and inside the image. */
export function resizeFaceBox(box: FaceBox, ds: number, width: number, height: number): FaceBox {
  const s = Math.round(clamp(box.s + ds, minFaceSide(width, height), Math.min(width - box.x, height - box.y)));

  return { x: box.x, y: box.y, s };
}

/** Arrow keys move the box by a small step; with Shift, right and down grow it while left and up shrink it. */
export function faceBoxKey(box: FaceBox, key: string, shift: boolean, width: number, height: number): FaceBox | null {
  const step = Math.max(1, Math.round(Math.min(width, height) / 50));
  const dx = key === "ArrowLeft" ? -step : key === "ArrowRight" ? step : 0;
  const dy = key === "ArrowUp" ? -step : key === "ArrowDown" ? step : 0;

  if (!dx && !dy) return null;

  return shift ? resizeFaceBox(box, dx + dy, width, height) : moveFaceBox(box, dx, dy, width, height);
}

export const sameFaceBox = (a: FaceBox, b: FaceBox) => a.x === b.x && a.y === b.y && a.s === b.s;

const percent = (value: number, of: number) => `${String((value / of) * 100)}%`;

/** Place the box over the whole image, in percentages of the image. */
export function faceBoxFrame(box: FaceBox, width: number, height: number) {
  return { left: percent(box.x, width), top: percent(box.y, height), width: percent(box.s, width), height: percent(box.s, height) };
}

/** Place the whole image inside a square preview so that only the box shows. */
export function faceBoxPreview(box: FaceBox, width: number) {
  return { width: percent(width, box.s), left: percent(-box.x, box.s), top: percent(-box.y, box.s) };
}
