/** Standalone document body image syntax matching `fireside_docs.body_images`. */

export interface BodyImage {
  alt: string;
  assetId: string;
}

const STANDALONE_BLOCK_RE = /^ {0,3}!\[([^\]\r\n]*)\]\(asset:(med_[A-Za-z0-9_-]+)\)[ \t]*$/;
const FENCE_OPEN_RE = /^ {0,3}(`{3,}|~{3,})(.*)$/;
const ATX_HEADING_RE = /^ {0,3}#{1,6}(?:[ \t]|$)/;
const THEMATIC_BREAK_RE = /^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$/;
const BLOCKQUOTE_RE = /^ {0,3}>/;
const LIST_INTERRUPT_RE = /^ {0,3}(?:[-*+][ \t]+\S|1[.)][ \t]+\S)/;

/** Parse a single standalone image block (`![alt](asset:<asset_id>)`), or return null. */
export function parseBodyImageBlock(markdown: string): BodyImage | null {
  if (markdown.includes("\n") || markdown.includes("\r")) return null;
  const match = STANDALONE_BLOCK_RE.exec(markdown);

  if (!match) return null;

  return { alt: match[1], assetId: match[2] };
}

/** Format a standalone body image block whose alt text safely round-trips. */
export function formatBodyImageBlock(alt: string, assetId: string): string {
  const safeAlt = alt.replace(/[\r\n]+/g, " ").replaceAll("]", "");

  return `![${safeAlt}](asset:${assetId})`;
}

function fenceOpen(line: string): { char: string; length: number } | null {
  const match = FENCE_OPEN_RE.exec(line);

  if (!match) return null;
  const [, marker, info] = match;

  if (marker.startsWith("`") && info.includes("`")) return null;

  return { char: marker[0], length: marker.length };
}

function fenceClose(line: string, char: string, length: number): boolean {
  const trimmedRight = line.replace(/[ \t]+$/, "");
  const leading = trimmedRight.length - trimmedRight.replace(/^ +/, "").length;

  if (leading > 3) return false;
  const core = trimmedRight.slice(leading);

  return core.length >= length && core === char.repeat(core.length);
}

function prevAllowsStandalone(lines: readonly string[], index: number, closedFences: ReadonlySet<number>): boolean {
  if (index === 0) return true;
  const prev = lines[index - 1];

  if (!prev.trim()) return true;

  return closedFences.has(index - 1) || ATX_HEADING_RE.test(prev) || THEMATIC_BREAK_RE.test(prev);
}

function nextAllowsStandalone(lines: readonly string[], index: number): boolean {
  if (index + 1 >= lines.length) return true;
  const next = lines[index + 1];

  if (!next.trim()) return true;

  return ATX_HEADING_RE.test(next) || fenceOpen(next) !== null || BLOCKQUOTE_RE.test(next) || LIST_INTERRUPT_RE.test(next);
}

/** Extract every standalone-paragraph body image in document order, skipping fenced code blocks. */
export function extractBodyImages(markdown: string): BodyImage[] {
  if (!markdown.includes("asset:")) return [];
  const lines = markdown.replace(/\r\n?/g, "\n").split("\n");
  const found: BodyImage[] = [];
  let fence: { char: string; length: number } | null = null;
  const closedFences = new Set<number>();

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];

    if (fence) {
      if (fenceClose(line, fence.char, fence.length)) {
        fence = null;
        closedFences.add(i);
      }

      continue;
    }

    const opened = fenceOpen(line);

    if (opened) {
      fence = opened;

      continue;
    }

    const match = STANDALONE_BLOCK_RE.exec(line);

    if (!match) continue;

    if (prevAllowsStandalone(lines, i, closedFences) && nextAllowsStandalone(lines, i)) {
      found.push({ alt: match[1], assetId: match[2] });
    }
  }

  return found;
}

/** Return true when `markdown` contains at least one standalone-paragraph body asset image. */
export function hasStandaloneBodyImage(markdown: string): boolean {
  return extractBodyImages(markdown).length > 0;
}
