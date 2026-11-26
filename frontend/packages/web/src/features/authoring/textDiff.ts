// Paragraph alignment (ported from PR #13's LCS + shingle similarity + banded weighted DP)
// and Myers O(ND) word/character-level inline diff for proposal review.
// Kept runtime self-contained (no external imports) so node --test imports it directly.

export type DiffSplitMode = "prose" | "lines";

export interface InlineDiffSpan {
  kind: "equal" | "removed" | "added";
  text: string;
}

export interface PaneDiffSpan {
  kind: "equal" | "removed" | "added";
  text: string;
}

export type TwoWayDiffItem =
  | { kind: "collapsed"; paragraphs: string[] }
  | { kind: "modified"; before: string; after: string; spans: InlineDiffSpan[] }
  | { kind: "added"; after: string }
  | { kind: "removed"; before: string };

export type ThreeWayRowStatus = "unchanged" | "conflict" | "proposal_only" | "current_only" | "converged";

export interface ThreeWayDiffRow {
  kind: "row";
  status: ThreeWayRowStatus;
  base: string | null;
  ours: string | null;
  theirs: string | null;
  baseSpans: PaneDiffSpan[];
  oursSpans: PaneDiffSpan[];
  theirsSpans: PaneDiffSpan[];
}

export type ThreeWayDiffItem =
  | { kind: "collapsed"; paragraphs: string[] }
  | ThreeWayDiffRow;

// Constants mirrored from backend fireside_docs/domain/collaboration.py (PR #13).
const MAX_FINGERPRINT_CHARS = 4096;
const EXACT_SCORE_BASE = 10_000;
const EXACT_LEN_BONUS_MAX = 50;
const SIMILAR_SCORE_SCALE = 9_300;
const MIN_MATCH_SIMILARITY = 0.35;
const DP_FULL_CELL_LIMIT = 4096;
const DP_BAND_WIDTH = 32;
const HUNT_SZYMANSKI_PAIR_LIMIT = 50_000;
const MYERS_MAX_D = 800;
const MYERS_MAX_TOKENS = 4000;

const CIRCLED_NUMBERS = [
  "①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨", "⑩",
  "⑪", "⑫", "⑬", "⑭", "⑮", "⑯", "⑰", "⑱", "⑲", "⑳",
] as const;

export function circledNumber(index: number): string {
  return index >= 0 && index < CIRCLED_NUMBERS.length ? CIRCLED_NUMBERS[index] : `(${String(index + 1)})`;
}

/** Split text into paragraphs (preserving fenced code blocks) or individual lines. */
export function splitDiffParagraphs(text: string, mode: DiffSplitMode = "prose"): string[] {
  if (!text) return [];
  const normalized = text.replace(/\r\n?/g, "\n");

  if (mode === "lines") {
    return normalized.split("\n");
  }

  const lines = normalized.split("\n");
  const blocks: string[] = [];
  let current: string[] = [];
  let fenceChar: "`" | "~" | null = null;
  let fenceLen = 0;

  const flush = () => {
    if (!current.length) return;
    const joined = current.join("\n").trimEnd();

    if (joined.length > 0) blocks.push(joined);
    current = [];
  };

  for (const line of lines) {
    const trimmed = line.trimStart();

    if (fenceChar) {
      current.push(line);
      const closeMatch = /^(`{3,}|~{3,})\s*$/.exec(trimmed);

      if (closeMatch?.[1].startsWith(fenceChar) && closeMatch[1].length >= fenceLen) {
        fenceChar = null;
        fenceLen = 0;
      }

      continue;
    }

    const openMatch = /^(`{3,}|~{3,})/.exec(trimmed);

    if (openMatch) {
      if (current.length) flush();
      fenceChar = openMatch[1].startsWith("~") ? "~" : "`";
      fenceLen = openMatch[1].length;
      current.push(line);
      continue;
    }

    if (/^[ \t]*$/.test(line)) {
      flush();
    } else {
      current.push(line);
    }
  }

  flush();

  return blocks;
}

// ---------------------------------------------------------------------------
// PR #13 paragraph alignment: shingles + Hunt-Szymanski LCS + banded DP
// ---------------------------------------------------------------------------

interface ParagraphSummary {
  text: string;
  shingles: Map<string, number>;
  shingleTotal: number;
}

function sampleText(text: string): string {
  if (text.length <= MAX_FINGERPRINT_CHARS) return text;
  const chunk = Math.floor(MAX_FINGERPRINT_CHARS / 3);
  const mid = Math.floor((text.length - chunk) / 2);

  return `${text.slice(0, chunk)}\0${text.slice(mid, mid + chunk)}\0${text.slice(-chunk)}`;
}

function isAsciiString(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    if (value.charCodeAt(i) >= 128) return false;
  }

  return true;
}

interface ShingleSet {
  map: Map<string, number>;
  total: number;
}

function buildShingles(text: string): ShingleSet {
  const map = new Map<string, number>();

  if (text.length < 2) return { map, total: 0 };
  const sample = sampleText(text);
  const n = sample.length;
  let total = 0;

  for (let i = 0; i < n - 1; i++) {
    if (sample.charCodeAt(i) >= 128 || sample.charCodeAt(i + 1) >= 128) {
      const gram = sample.slice(i, i + 2);
      map.set(gram, (map.get(gram) ?? 0) + 1);
      total++;
    }
  }

  if (n >= 3) {
    for (let i = 0; i < n - 2; i++) {
      const sub = sample.slice(i, i + 3);

      if (isAsciiString(sub)) {
        map.set(sub, (map.get(sub) ?? 0) + 1);
        total++;
      }
    }
  }

  return { map, total };
}

function summarizeParagraph(text: string): ParagraphSummary {
  const { map, total } = buildShingles(text);

  return { text, shingles: map, shingleTotal: total };
}

function shortCharRatio(a: string, b: string): number {
  const m = a.length;
  const n = b.length;

  if (!m || !n) return 0;
  let prev = Array.from({ length: n + 1 }, () => 0);

  for (let i = 1; i <= m; i++) {
    const next = Array.from({ length: n + 1 }, () => 0);

    for (let j = 1; j <= n; j++) {
      next[j] = a[i - 1] === b[j - 1] ? prev[j - 1] + 1 : Math.max(prev[j], next[j - 1]);
    }

    prev = next;
  }

  return (2 * prev[n]) / (m + n);
}

function shingleSimilarity(a: ParagraphSummary, b: ParagraphSummary): number {
  if (!a.text || !b.text) return 0;

  if (a.text === b.text) return 1;

  if (a.shingleTotal === 0 || b.shingleTotal === 0) return shortCharRatio(a.text, b.text);
  const [small, large] = a.shingles.size <= b.shingles.size ? [a.shingles, b.shingles] : [b.shingles, a.shingles];
  let inter = 0;

  for (const [gram, count] of small) {
    const other = large.get(gram);

    if (other !== undefined) inter += count < other ? count : other;
  }

  if (inter === 0) return 0;
  const dice = (2 * inter) / (a.shingleTotal + b.shingleTotal);
  const damped = inter / (Math.min(a.shingleTotal, b.shingleTotal) + 12);

  return dice >= damped ? dice : damped;
}

function pairScore(oldItem: ParagraphSummary, newItem: ParagraphSummary): number {
  if (oldItem.text === newItem.text) {
    return EXACT_SCORE_BASE + Math.min(EXACT_LEN_BONUS_MAX, Math.floor(newItem.text.length / 20));
  }

  if (!oldItem.text || !newItem.text) return 0;
  const sim = shingleSimilarity(oldItem, newItem);

  if (sim < MIN_MATCH_SIMILARITY) return 0;

  return Math.floor(sim * SIMILAR_SCORE_SCALE);
}

function bisectLeft(values: readonly number[], target: number): number {
  let lo = 0;
  let hi = values.length;

  while (lo < hi) {
    const mid = (lo + hi) >>> 1;

    if (values[mid] < target) lo = mid + 1;
    else hi = mid;
  }

  return lo;
}

function exactLcsHuntSzymanski(
  oldItems: readonly ParagraphSummary[],
  positionsByKey: ReadonlyMap<string, readonly number[]>,
): [number, number][] {
  const tails: number[] = [];
  const tailNodes: number[] = [];
  const prevNode: number[] = [];
  const nodePairs: [number, number][] = [];

  for (let i = 0; i < oldItems.length; i++) {
    const js = positionsByKey.get(oldItems[i].text);

    if (!js?.length) continue;

    for (const j of js) {
      const pos = bisectLeft(tails, j);
      const nodeIdx = nodePairs.length;
      nodePairs.push([i, j]);
      prevNode.push(pos > 0 ? tailNodes[pos - 1] : -1);

      if (pos === tails.length) {
        tails.push(j);
        tailNodes.push(nodeIdx);
      } else {
        tails[pos] = j;
        tailNodes[pos] = nodeIdx;
      }
    }
  }

  if (!tailNodes.length) return [];
  const result: [number, number][] = [];
  let cur = tailNodes[tailNodes.length - 1];

  while (cur >= 0) {
    result.push(nodePairs[cur]);
    cur = prevNode[cur];
  }

  result.reverse();

  return result;
}

function exactLcs(oldItems: readonly ParagraphSummary[], newItems: readonly ParagraphSummary[]): [number, number][] {
  const positionsByKey = new Map<string, number[]>();

  for (let j = newItems.length - 1; j >= 0; j--) {
    const key = newItems[j].text;
    const list = positionsByKey.get(key);

    if (list) list.push(j);
    else positionsByKey.set(key, [j]);
  }

  let totalPairs = 0;

  for (const item of oldItems) {
    totalPairs += positionsByKey.get(item.text)?.length ?? 0;
  }

  if (totalPairs === 0) return [];

  if (totalPairs <= HUNT_SZYMANSKI_PAIR_LIMIT) {
    return exactLcsHuntSzymanski(oldItems, positionsByKey);
  }

  // Fallback for highly repetitive huge inputs: greedy monotone anchor matching.
  const pairs: [number, number][] = [];
  let nextMinJ = 0;

  for (let i = 0; i < oldItems.length; i++) {
    const js = positionsByKey.get(oldItems[i].text);

    if (!js) continue;

    // js is descending; find smallest j >= nextMinJ.
    for (let k = js.length - 1; k >= 0; k--) {
      if (js[k] >= nextMinJ) {
        pairs.push([i, js[k]]);
        nextMinJ = js[k] + 1;
        break;
      }
    }
  }

  return pairs;
}

function prevDpScore(prevDp: readonly number[], prevLo: number, prevHi: number, j: number): number {
  if (j < prevLo) return 0;

  if (j > prevHi) return prevDp[prevDp.length - 1];

  return prevDp[j - prevLo];
}

function backtrackDp(
  choiceRows: readonly (readonly number[])[],
  jLos: readonly number[],
  jHis: readonly number[],
  m: number,
  n: number,
): [number, number][] {
  const pairs: [number, number][] = [];
  let i = m;
  let j = n;

  while (i > 0 && j > 0) {
    if (j < jLos[i]) break;

    if (j > jHis[i]) j = jHis[i];
    const choice = choiceRows[i][j - jLos[i]];

    if (choice === 2) {
      pairs.push([i - 1, j - 1]);
      i--;
      j--;
    } else if (choice === 1) {
      j--;
    } else {
      i--;
    }
  }

  pairs.reverse();

  return pairs;
}

function alignWeightedDp(
  oldItems: readonly ParagraphSummary[],
  newItems: readonly ParagraphSummary[],
  band: number,
): [number, number][] {
  const m = oldItems.length;
  const n = newItems.length;

  if (m === 0 || n === 0) return [];
  const jLos: number[] = [0];
  const jHis: number[] = [Math.min(n, band)];
  const dpRows: number[][] = [Array.from({ length: jHis[0] + 1 }, () => 0)];
  const choiceRows: number[][] = [Array.from({ length: jHis[0] + 1 }, () => 0)];

  for (let i = 1; i <= m; i++) {
    const center = Math.floor((i * n) / m);
    const lo = Math.max(0, center - band);
    const hi = Math.min(n, center + band);
    jLos.push(lo);
    jHis.push(hi);
    const prevLo = jLos[i - 1];
    const prevHi = jHis[i - 1];
    const prevDp = dpRows[i - 1];
    const oldItem = oldItems[i - 1];

    const rowDp: number[] = [];
    const rowChoice: number[] = [];

    for (let j = lo; j <= hi; j++) {
      let best = prevDpScore(prevDp, prevLo, prevHi, j);
      let choice = 0;

      if (j > lo && rowDp[rowDp.length - 1] > best) {
        best = rowDp[rowDp.length - 1];
        choice = 1;
      }

      if (j > 0) {
        const score = pairScore(oldItem, newItems[j - 1]);

        if (score > 0) {
          const cand = prevDpScore(prevDp, prevLo, prevHi, j - 1) + score;

          if (cand > best) {
            best = cand;
            choice = 2;
          }
        }
      }

      rowDp.push(best);
      rowChoice.push(choice);
    }

    dpRows.push(rowDp);
    choiceRows.push(rowChoice);
  }

  return backtrackDp(choiceRows, jLos, jHis, m, n);
}

/** Align two sequences of paragraphs via prefix/suffix trim + Hunt-Szymanski LCS + banded similarity DP. */
export function alignParagraphs(oldParagraphs: readonly string[], newParagraphs: readonly string[]): [number, number][] {
  const m = oldParagraphs.length;
  const n = newParagraphs.length;

  if (m === 0 || n === 0) return [];

  let prefix = 0;
  const limit = Math.min(m, n);

  while (prefix < limit && oldParagraphs[prefix] === newParagraphs[prefix]) prefix++;

  let oldEnd = m;
  let newEnd = n;

  while (oldEnd > prefix && newEnd > prefix && oldParagraphs[oldEnd - 1] === newParagraphs[newEnd - 1]) {
    oldEnd--;
    newEnd--;
  }

  const matched: [number, number][] = [];

  for (let i = 0; i < prefix; i++) matched.push([i, i]);

  const midOldCount = oldEnd - prefix;
  const midNewCount = newEnd - prefix;

  if (midOldCount > 0 && midNewCount > 0) {
    const oldSummaries = oldParagraphs.slice(prefix, oldEnd).map(summarizeParagraph);
    const newSummaries = newParagraphs.slice(prefix, newEnd).map(summarizeParagraph);

    if (midOldCount * midNewCount <= DP_FULL_CELL_LIMIT) {
      for (const [oi, nj] of alignWeightedDp(oldSummaries, newSummaries, Math.max(midOldCount, midNewCount))) {
        matched.push([prefix + oi, prefix + nj]);
      }
    } else {
      const anchors = exactLcs(oldSummaries, newSummaries);
      const sentinel: [number, number] = [midOldCount, midNewCount];
      let prevOld = -1;
      let prevNew = -1;

      for (const [ancOld, ancNew] of [...anchors, sentinel]) {
        const gapOld = oldSummaries.slice(prevOld + 1, ancOld);
        const gapNew = newSummaries.slice(prevNew + 1, ancNew);

        if (gapOld.length && gapNew.length) {
          const gapBand = gapOld.length * gapNew.length <= DP_FULL_CELL_LIMIT
            ? Math.max(gapOld.length, gapNew.length)
            : DP_BAND_WIDTH;

          for (const [oi, nj] of alignWeightedDp(gapOld, gapNew, gapBand)) {
            matched.push([prefix + prevOld + 1 + oi, prefix + prevNew + 1 + nj]);
          }
        }

        if (ancOld < midOldCount && ancNew < midNewCount) {
          matched.push([prefix + ancOld, prefix + ancNew]);
        }

        prevOld = ancOld;
        prevNew = ancNew;
      }
    }
  }

  for (let offset = 0; offset < m - oldEnd; offset++) {
    matched.push([oldEnd + offset, newEnd + offset]);
  }

  return matched;
}

// ---------------------------------------------------------------------------
// Myers O(ND) inline word/CJK diff with common-affix fallback
// ---------------------------------------------------------------------------

const TOKEN_RE = /([A-Za-z0-9_']+|\s+|[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]|[^\sA-Za-z0-9_'\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]+)/gu;

export function tokenizeForDiff(text: string): string[] {
  if (!text) return [];

  return text.match(TOKEN_RE) ?? [text];
}

function myersTokens(a: readonly string[], b: readonly string[]): InlineDiffSpan[] | null {
  const n = a.length;
  const m = b.length;
  const maxD = Math.min(n + m, MYERS_MAX_D);
  const offset = maxD;
  const v = new Int32Array(2 * maxD + 1);
  const trace: Int32Array[] = [];

  for (let d = 0; d <= maxD; d++) {
    trace.push(v.slice());

    for (let k = -d; k <= d; k += 2) {
      let x: number;

      if (k === -d || (k !== d && v[offset + k - 1] < v[offset + k + 1])) {
        x = v[offset + k + 1];
      } else {
        x = v[offset + k - 1] + 1;
      }

      let y = x - k;

      while (x < n && y < m && a[x] === b[y]) {
        x++;
        y++;
      }

      v[offset + k] = x;

      if (x >= n && y >= m) {
        return backtrackMyers(trace, a, b, d, offset);
      }
    }
  }

  return null;
}

function backtrackMyers(
  trace: readonly Int32Array[],
  a: readonly string[],
  b: readonly string[],
  finalD: number,
  offset: number,
): InlineDiffSpan[] {
  const reversed: InlineDiffSpan[] = [];
  let x = a.length;
  let y = b.length;

  for (let d = finalD; d > 0; d--) {
    const prevV = trace[d];
    const k = x - y;
    let prevK: number;

    if (k === -d || (k !== d && prevV[offset + k - 1] < prevV[offset + k + 1])) {
      prevK = k + 1;
    } else {
      prevK = k - 1;
    }

    const prevX = prevV[offset + prevK];
    const prevY = prevX - prevK;

    while (x > prevX && y > prevY) {
      reversed.push({ kind: "equal", text: a[x - 1] });
      x--;
      y--;
    }

    if (x === prevX) {
      reversed.push({ kind: "added", text: b[y - 1] });
      y--;
    } else {
      reversed.push({ kind: "removed", text: a[x - 1] });
      x--;
    }
  }

  while (x > 0 && y > 0) {
    reversed.push({ kind: "equal", text: a[x - 1] });
    x--;
    y--;
  }

  reversed.reverse();

  return reversed;
}

function commonAffixFallback(a: readonly string[], b: readonly string[]): InlineDiffSpan[] {
  const spans: InlineDiffSpan[] = [];

  if (a.length) spans.push({ kind: "removed", text: a.join("") });

  if (b.length) spans.push({ kind: "added", text: b.join("") });

  return spans;
}

function mergeAdjacentSpans(spans: readonly InlineDiffSpan[]): InlineDiffSpan[] {
  const out: InlineDiffSpan[] = [];

  for (const span of spans) {
    if (!span.text) continue;
    const prev = out.at(-1);

    if (prev?.kind === span.kind) prev.text += span.text;
    else out.push({ kind: span.kind, text: span.text });
  }

  return out;
}

/** Order removed before added inside changed hunks and bridge lone whitespace between changes. */
function normalizeInlineSpans(raw: readonly InlineDiffSpan[]): InlineDiffSpan[] {
  const merged = mergeAdjacentSpans(raw);
  const out: InlineDiffSpan[] = [];
  let i = 0;

  while (i < merged.length) {
    if (merged[i].kind === "equal") {
      out.push(merged[i]);
      i++;
      continue;
    }

    let removed = "";
    let added = "";

    while (i < merged.length) {
      const cur = merged[i];

      if (cur.kind === "removed") {
        removed += cur.text;
        i++;
      } else if (cur.kind === "added") {
        added += cur.text;
        i++;
      } else if (/^\s+$/.test(cur.text) && i + 1 < merged.length && merged[i + 1].kind !== "equal") {
        // Bridge a whitespace separator between consecutive changed words so phrases read cleanly.
        removed += cur.text;
        added += cur.text;
        i++;
      } else {
        break;
      }
    }

    if (removed) out.push({ kind: "removed", text: removed });

    if (added) out.push({ kind: "added", text: added });
  }

  return mergeAdjacentSpans(out);
}

/** Compute word/CJK-level Myers diff spans between two strings (lossless in both directions). */
export function diffInlineTokens(before: string, after: string): InlineDiffSpan[] {
  if (before === after) return before ? [{ kind: "equal", text: before }] : [];

  if (!before) return [{ kind: "added", text: after }];

  if (!after) return [{ kind: "removed", text: before }];

  const a = tokenizeForDiff(before);
  const b = tokenizeForDiff(after);

  let prefix = 0;
  const limit = Math.min(a.length, b.length);

  while (prefix < limit && a[prefix] === b[prefix]) prefix++;

  let aEnd = a.length;
  let bEnd = b.length;

  while (aEnd > prefix && bEnd > prefix && a[aEnd - 1] === b[bEnd - 1]) {
    aEnd--;
    bEnd--;
  }

  const raw: InlineDiffSpan[] = [];

  if (prefix > 0) raw.push({ kind: "equal", text: a.slice(0, prefix).join("") });

  const midA = a.slice(prefix, aEnd);
  const midB = b.slice(prefix, bEnd);

  if (midA.length || midB.length) {
    const midSpans = midA.length + midB.length <= MYERS_MAX_TOKENS
      ? myersTokens(midA, midB) ?? commonAffixFallback(midA, midB)
      : commonAffixFallback(midA, midB);

    raw.push(...midSpans);
  }

  if (aEnd < a.length) raw.push({ kind: "equal", text: a.slice(aEnd).join("") });

  return normalizeInlineSpans(raw);
}

export function projectBeforeSpans(spans: readonly InlineDiffSpan[]): PaneDiffSpan[] {
  const out: PaneDiffSpan[] = [];

  for (const span of spans) {
    if (span.kind === "added" || !span.text) continue;
    const prev = out.at(-1);

    if (prev?.kind === span.kind) prev.text += span.text;
    else out.push({ kind: span.kind, text: span.text });
  }

  return out;
}

export function projectAfterSpans(spans: readonly InlineDiffSpan[]): PaneDiffSpan[] {
  const out: PaneDiffSpan[] = [];

  for (const span of spans) {
    if (span.kind === "removed" || !span.text) continue;
    const prev = out.at(-1);

    if (prev?.kind === span.kind) prev.text += span.text;
    else out.push({ kind: span.kind, text: span.text });
  }

  return out;
}

function markBaseDeletedOffsets(base: string, other: string | null, changedFlags: Uint8Array): void {
  if (other === null) {
    changedFlags.fill(1);

    return;
  }

  if (other === base) return;
  const spans = diffInlineTokens(base, other);
  let pos = 0;

  for (const span of spans) {
    if (span.kind === "added") continue;
    const end = pos + span.text.length;

    if (span.kind === "removed") {
      for (let i = pos; i < end; i++) changedFlags[i] = 1;
    }

    pos = end;
  }
}

function buildBaseThreeWaySpans(base: string, ours: string | null, theirs: string | null): PaneDiffSpan[] {
  if (!base) return [];
  const flags = new Uint8Array(base.length);
  markBaseDeletedOffsets(base, ours, flags);
  markBaseDeletedOffsets(base, theirs, flags);
  const out: PaneDiffSpan[] = [];
  let start = 0;

  while (start < base.length) {
    const flag = flags[start];
    let end = start + 1;

    while (end < base.length && flags[end] === flag) end++;
    out.push({ kind: flag ? "removed" : "equal", text: base.slice(start, end) });
    start = end;
  }

  return out;
}

// ---------------------------------------------------------------------------
// Two-way & three-way paragraph diff builders (with unchanged folding)
// ---------------------------------------------------------------------------

/** Build paragraph-aligned two-way diff with consecutive unchanged paragraphs collapsed. */
export function buildTwoWayDiff(before: string, after: string, mode: DiffSplitMode = "prose"): TwoWayDiffItem[] {
  const oldParas = splitDiffParagraphs(before, mode);
  const newParas = splitDiffParagraphs(after, mode);
  const pairs = alignParagraphs(oldParas, newParas);
  const items: TwoWayDiffItem[] = [];
  let unchangedBuf: string[] = [];

  const flushUnchanged = () => {
    if (!unchangedBuf.length) return;
    items.push({ kind: "collapsed", paragraphs: unchangedBuf });
    unchangedBuf = [];
  };

  let oi = 0;
  let nj = 0;
  const sentinel: [number, number] = [oldParas.length, newParas.length];

  for (const [matchO, matchN] of [...pairs, sentinel]) {
    while (oi < matchO) {
      flushUnchanged();
      items.push({ kind: "removed", before: oldParas[oi] });
      oi++;
    }

    while (nj < matchN) {
      flushUnchanged();
      items.push({ kind: "added", after: newParas[nj] });
      nj++;
    }

    if (matchO < oldParas.length && matchN < newParas.length) {
      const oldText = oldParas[matchO];
      const newText = newParas[matchN];

      if (oldText === newText) {
        unchangedBuf.push(oldText);
      } else {
        flushUnchanged();
        items.push({ kind: "modified", before: oldText, after: newText, spans: diffInlineTokens(oldText, newText) });
      }

      oi = matchO + 1;
      nj = matchN + 1;
    }
  }

  flushUnchanged();

  return items;
}

function makeThreeWayRow(base: string | null, ours: string | null, theirs: string | null): ThreeWayDiffRow {
  let status: ThreeWayRowStatus;

  if (base !== null) {
    if (ours === base && theirs === base) status = "unchanged";
    else if (ours === theirs) status = "converged";
    else if (theirs === base) status = "proposal_only";
    else if (ours === base) status = "current_only";
    else status = "conflict";
  } else if (ours === theirs) {
    status = "unchanged";
  } else if (ours !== null && theirs !== null) {
    status = "conflict";
  } else if (ours !== null) {
    status = "proposal_only";
  } else {
    status = "current_only";
  }

  if (status === "unchanged") {
    const text = base ?? ours ?? theirs ?? "";
    const equalSpan: PaneDiffSpan[] = text ? [{ kind: "equal", text }] : [];

    return {
      kind: "row",
      status,
      base,
      ours,
      theirs,
      baseSpans: base !== null ? equalSpan : [],
      oursSpans: ours !== null ? equalSpan : [],
      theirsSpans: theirs !== null ? equalSpan : [],
    };
  }

  if (base !== null) {
    const baseSpans = buildBaseThreeWaySpans(base, ours, theirs);
    const oursSpans = ours === null ? [] : projectAfterSpans(diffInlineTokens(base, ours));
    const theirsSpans = theirs === null ? [] : projectAfterSpans(diffInlineTokens(base, theirs));

    return { kind: "row", status, base, ours, theirs, baseSpans, oursSpans, theirsSpans };
  }

  // No base paragraph (concurrent insertion or missing_baseline): compare ours against theirs directly.
  if (ours !== null && theirs !== null) {
    const spans = diffInlineTokens(theirs, ours);

    return {
      kind: "row",
      status,
      base: null,
      ours,
      theirs,
      baseSpans: [],
      oursSpans: projectAfterSpans(spans),
      theirsSpans: projectBeforeSpans(spans).map((span) => (span.kind === "removed" ? { kind: "added", text: span.text } : span)),
    };
  }

  return {
    kind: "row",
    status,
    base: null,
    ours,
    theirs,
    baseSpans: [],
    oursSpans: ours ? [{ kind: "added", text: ours }] : [],
    theirsSpans: theirs ? [{ kind: "added", text: theirs }] : [],
  };
}

function alignInsertionGap(oursGap: readonly string[], theirsGap: readonly string[]): ThreeWayDiffRow[] {
  if (!oursGap.length && !theirsGap.length) return [];

  if (!oursGap.length) return theirsGap.map((t) => makeThreeWayRow(null, null, t));

  if (!theirsGap.length) return oursGap.map((o) => makeThreeWayRow(null, o, null));

  const pairs = alignParagraphs(oursGap, theirsGap);
  const rows: ThreeWayDiffRow[] = [];
  let oi = 0;
  let ti = 0;
  const sentinel: [number, number] = [oursGap.length, theirsGap.length];

  for (const [matchO, matchT] of [...pairs, sentinel]) {
    while (oi < matchO) {
      rows.push(makeThreeWayRow(null, oursGap[oi], null));
      oi++;
    }

    while (ti < matchT) {
      rows.push(makeThreeWayRow(null, null, theirsGap[ti]));
      ti++;
    }

    if (matchO < oursGap.length && matchT < theirsGap.length) {
      rows.push(makeThreeWayRow(null, oursGap[matchO], theirsGap[matchT]));
      oi = matchO + 1;
      ti = matchT + 1;
    }
  }

  return rows;
}

/** Build paragraph-aligned three-way comparison (base / proposal / current) with unchanged paragraphs collapsed. */
export function buildThreeWayDiff(
  base: string,
  ours: string,
  theirs: string,
  mode: DiffSplitMode = "prose",
): ThreeWayDiffItem[] {
  const baseParas = splitDiffParagraphs(base, mode);
  const oursParas = splitDiffParagraphs(ours, mode);
  const theirsParas = splitDiffParagraphs(theirs, mode);

  const rawRows: ThreeWayDiffRow[] = [];

  if (!baseParas.length) {
    rawRows.push(...alignInsertionGap(oursParas, theirsParas));
  } else {
    const baseToOurs = new Map<number, number>(alignParagraphs(baseParas, oursParas));
    const baseToTheirs = new Map<number, number>(alignParagraphs(baseParas, theirsParas));
    let nextOurs = 0;
    let nextTheirs = 0;

    for (let b = 0; b < baseParas.length; b++) {
      const oIdx = baseToOurs.get(b);
      const tIdx = baseToTheirs.get(b);
      const oursGap = oIdx !== undefined && oIdx > nextOurs ? oursParas.slice(nextOurs, oIdx) : [];
      const theirsGap = tIdx !== undefined && tIdx > nextTheirs ? theirsParas.slice(nextTheirs, tIdx) : [];

      if (oursGap.length || theirsGap.length) {
        rawRows.push(...alignInsertionGap(oursGap, theirsGap));
      }

      if (oIdx !== undefined) nextOurs = oIdx + 1;

      if (tIdx !== undefined) nextTheirs = tIdx + 1;

      rawRows.push(makeThreeWayRow(
        baseParas[b],
        oIdx !== undefined ? oursParas[oIdx] : null,
        tIdx !== undefined ? theirsParas[tIdx] : null,
      ));
    }

    const tailOurs = oursParas.slice(nextOurs);
    const tailTheirs = theirsParas.slice(nextTheirs);

    if (tailOurs.length || tailTheirs.length) {
      rawRows.push(...alignInsertionGap(tailOurs, tailTheirs));
    }
  }

  const items: ThreeWayDiffItem[] = [];
  let unchangedBuf: string[] = [];

  const flushUnchanged = () => {
    if (!unchangedBuf.length) return;
    items.push({ kind: "collapsed", paragraphs: unchangedBuf });
    unchangedBuf = [];
  };

  for (const row of rawRows) {
    if (row.status === "unchanged") {
      unchangedBuf.push(row.base ?? row.ours ?? row.theirs ?? "");
    } else {
      flushUnchanged();
      items.push(row);
    }
  }

  flushUnchanged();

  return items;
}
