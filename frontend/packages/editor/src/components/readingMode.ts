export type ProseMeasure = "cjk" | "latin";

/** Normalize a heading or document title for duplicate-title comparison. */
export function normalizeHeadingTitle(value: string): string {
  return value
    .replace(/^#+\s*/, "")
    .replace(/\s+/g, " ")
    .trim()
    .toLocaleLowerCase();
}

/** Return true when the leading H1 text duplicates the document title shown above the editor. */
export function isDuplicateLeadingH1(firstHeadingText: string, documentTitle?: string): boolean {
  if (!documentTitle) return false;

  const title = normalizeHeadingTitle(documentTitle);
  const heading = normalizeHeadingTitle(firstHeadingText);

  return Boolean(title && heading && title === heading);
}

/** Choose a CJK (38em) or Latin (68ch) prose measure from the document's visible characters. */
export function detectProseMeasure(text: string): ProseMeasure {
  let cjk = 0;
  let latin = 0;

  for (const ch of text) {
    const code = ch.codePointAt(0) ?? 0;

    if ((code >= 0x3400 && code <= 0x9fff) || (code >= 0xf900 && code <= 0xfaff)) cjk += 1;
    else if ((code >= 0x41 && code <= 0x5a) || (code >= 0x61 && code <= 0x7a)) latin += 1;
  }

  if (cjk >= 12) return "cjk";

  if (cjk > 0 && cjk / (cjk + latin) >= 0.15) return "cjk";

  if (latin > 0) return "latin";

  return "cjk";
}
