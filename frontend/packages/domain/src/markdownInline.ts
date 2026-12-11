export type StoryInlineNode =
  | { readonly kind: "text"; readonly text: string }
  | { readonly kind: "strong"; readonly text: string }
  | { readonly kind: "em"; readonly text: string }
  | { readonly kind: "strong-em"; readonly text: string }
  | { readonly kind: "del"; readonly text: string }
  | { readonly kind: "code"; readonly text: string };

export type DocumentSpan = { kind: "text" | "code" | "strong" | "em"; text: string } | { kind: "link"; text: string; target: string };

export interface ReadingSpan { kind: "text" | "strong" | "em" | "code"; text: string }


const documentEscape = /\\(?<escape>[\\[\]*_`])/;
const storyEscape = /\\(?<escape>[\\*_~`])/;
const code = /`(?<code>[^`]+)`/;
const reference = /\[\[(?<reference>[^\]\n]+)\]\]/;
const link = /\[(?<label>[^\]\n]+)\]\((?<href>[^\s)]+)\)/;
const boldItalic = /\*\*\*(?<boldItalic>[^*\n]+)\*\*\*/;
const bold = /\*\*(?<bold>[^*]+)\*\*/;
const boldUnderscore = /(?<![\p{L}\p{N}])__(?<boldUnderscore>[^_\n]+)__(?![\p{L}\p{N}])/u;
const italic = /\*(?<italic>[^*]+)\*/;
const italicUnderscore = /(?<![\p{L}\p{N}])_(?<italicUnderscore>[^_\n]+)_(?![\p{L}\p{N}])/u;
const strike = /~~(?<strike>[^~\n]+)~~/;
const emphasis = [bold, boldUnderscore, italic, italicUnderscore];
const pattern = (entries: RegExp[]) => new RegExp(entries.map(entry => entry.source).join("|"), "gu");

const grammars = {
  document: pattern([documentEscape, code, reference, link, ...emphasis]),
  reading: pattern([code, ...emphasis]),
  story: pattern([storyEscape, /`(?<code>[^`\n]+)`/, boldItalic, /\*\*(?<bold>[^*\n]+)\*\*/, boldUnderscore, /\*(?<italic>[^*\n]+)\*/, italicUnderscore, strike]),
};

const referenceAtStart = new RegExp("^" + reference.source, "u");

function referenceParts(contents: string) {
  const [rawTarget, ...alias] = contents.split("|");

  return { target: rawTarget.trim(), label: alias.join("|").trim() };
}

export function parseDocumentReference(source: string) {
  const match = referenceAtStart.exec(source);

  if (!match?.groups) return;
  const { target, label } = referenceParts(match.groups.reference);

  if (target) return { raw: match[0], target, label };
}

const TRAILING_STREAM_PATTERNS: readonly { readonly re: RegExp; readonly kind: StoryInlineNode["kind"] }[] = [
  { re: /\*\*\*([^*\n]*)$/u, kind: "strong-em" },
  { re: /\*\*([^*\n]*)$/u, kind: "strong" },
  { re: /(?<![\p{L}\p{N}])__([^_\n]*)$/u, kind: "strong" },
  { re: /~~([^~\n]*)$/u, kind: "del" },
  { re: /`([^`\n]*)$/u, kind: "code" },
  { re: /\*([^*\n]*)$/u, kind: "em" },
  { re: /(?<![\p{L}\p{N}])_([^_\n]*)$/u, kind: "em" },
];

function appendPlain(target: (StoryInlineNode | DocumentSpan)[], text: string): void {
  if (!text) return;
  const last = target.at(-1);

  if (last?.kind === "text") {
    target[target.length - 1] = { kind: "text", text: last.text + text };

    return;
  }

  target.push({ kind: "text", text });
}

function appendStreamingTail(target: (StoryInlineNode | DocumentSpan)[], tail: string): void {
  if (!tail) return;

  for (const { re, kind } of TRAILING_STREAM_PATTERNS) {
    const match = re.exec(tail);

    if (!match) continue;
    const prefix = tail.slice(0, match.index);
    const inner = match[1];
    appendPlain(target, prefix);

    // Hold a lone opening delimiter until at least one visible character arrives.
    if (inner) target.push({ kind, text: inner });

    return;
  }

  // Strip a trailing lone backslash escape while streaming.
  const clean = tail.endsWith("\\") ? tail.slice(0, -1) : tail;
  appendPlain(target, clean);
}


export function markdownSpans(text: string, mode: "reading"): ReadingSpan[];
export function markdownSpans(text: string, mode: "document"): DocumentSpan[];
export function markdownSpans(text: string, mode: "story", streaming: boolean): StoryInlineNode[];
export function markdownSpans(text: string, mode: keyof typeof grammars, streaming = false): (StoryInlineNode | DocumentSpan)[] {
  const spans: (StoryInlineNode | DocumentSpan)[] = [];
  let from = 0;

  for (const match of text.matchAll(grammars[mode])) {
    const groups = match.groups;

    if (!groups) continue;
    appendPlain(spans, text.slice(from, match.index));

    if (groups.escape) appendPlain(spans, groups.escape);
    else if (groups.code) spans.push({ kind: "code", text: groups.code });
    else if (groups.reference) {
      const { target, label } = referenceParts(groups.reference);
      spans.push({ kind: "link", target: `wiki:${target}`, text: label || target });
    } else if (groups.href) spans.push({ kind: "link", target: groups.href, text: groups.label });
    else if (groups.boldItalic) spans.push({ kind: "strong-em", text: groups.boldItalic });
    else if (groups.strike) spans.push({ kind: "del", text: groups.strike });
    else if (groups.bold || groups.boldUnderscore) spans.push({ kind: "strong", text: groups.bold || groups.boldUnderscore });
    else spans.push({ kind: "em", text: groups.italic || groups.italicUnderscore });
    from = match.index + match[0].length;
  }

  const tail = text.slice(from);

  if (streaming) appendStreamingTail(spans, tail);
  else appendPlain(spans, tail);

  return spans;
}
