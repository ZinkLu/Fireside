/** Prefix heights keep variable-length paragraphs readable without mounting the whole manuscript. */
export function eventWindow(heights: readonly number[], scrollTop: number, viewport: number, overscan = 4) {
  const offsets = [0];
  for (const height of heights) offsets.push((offsets.at(-1) ?? 0) + Math.max(1, height));
  const search = (target: number) => {
    let low = 0, high = heights.length;
    while (low < high) { const mid = (low + high) >>> 1; if (offsets[mid + 1] < target) low = mid + 1; else high = mid; }
    return low;
  };
  const start = Math.max(0, search(scrollTop) - overscan);
  const end = Math.min(heights.length, search(scrollTop + viewport) + overscan + 1);
  return { start, end, before: offsets[start], after: (offsets.at(-1) ?? 0) - offsets[end] };
}
