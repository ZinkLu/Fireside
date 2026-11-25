/** UTF-16 offsets match textarea selections; the complete source guards repeated phrases and concurrent edits. */
export interface TextSelection { text: string; start: number; end: number }

export function captureTextSelection(text: string, start: number, end: number): TextSelection | null {
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end > text.length || end <= start) return null;
  const splitSurrogate = (offset: number) => offset > 0 && offset < text.length && /[\uD800-\uDBFF]/.test(text[offset - 1]) && /[\uDC00-\uDFFF]/.test(text[offset]);

  if (splitSurrogate(start) || splitSurrogate(end) || !text.slice(start, end).trim()) return null;

  return { text, start, end };
}

export function replaceTextSelection(current: string, selection: TextSelection, replacement: string): string | null {
  if (current !== selection.text || !captureTextSelection(selection.text, selection.start, selection.end)) return null;

  return current.slice(0, selection.start) + replacement + current.slice(selection.end);
}
