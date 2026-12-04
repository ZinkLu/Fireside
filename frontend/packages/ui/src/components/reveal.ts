// Advance through the cumulative stream faster when more text is waiting.
// minCps keeps short updates moving while large chunks still appear progressively.

export interface RevealPace {
  /** Minimum characters per second when nearly caught up. */
  minCps: number;
  /** Maximum characters per second for large chunks. */
  maxCps: number;
  /** Approximate time to catch up. */
  catchUpMs: number;
}

export const DEFAULT_PACE: RevealPace = { minCps: 64, maxCps: 900, catchUpMs: 500 };

/** Calm literary reading pace shared by Story Table live drafts and serial playback beats. */
export const STORY_PACE: RevealPace = { minCps: 28, maxCps: 48, catchUpMs: 1400 };

/** Advance the fractional position by dtMs. Clamp to the new length if a retry shortens the text. */
export function advanceReveal(shown: number, target: number, dtMs: number, pace: RevealPace = DEFAULT_PACE): number {
  if (target <= shown) return target;
  const backlog = target - shown;
  const cps = Math.min(pace.maxCps, Math.max(pace.minCps, (backlog * 1000) / pace.catchUpMs));

  // Limit the first animation frame after a background tab resumes.
  return Math.min(target, shown + (cps * Math.min(Math.max(dtMs, 0), 100)) / 1000);
}

/** Round to a renderable position without splitting a UTF-16 surrogate pair. */
export function revealCut(text: string, shown: number): number {
  let n = Math.min(Math.floor(shown), text.length);

  if (n > 0 && n < text.length) {
    const code = text.charCodeAt(n - 1);

    if (code >= 0xd800 && code <= 0xdbff) n += 1;
  }

  return n;
}
