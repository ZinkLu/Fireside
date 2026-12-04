export type ScriptLineKind = "speech" | "action";

const SCRIPT_WRAPPER_PAIRS: Readonly<Record<ScriptLineKind, readonly (readonly [string, string])[]>> = {
  speech: [["「", "」"], ["“", "”"], ["‘", "’"], ["\"", "\""], ["'", "'"]],
  action: [["（", "）"], ["(", ")"]],
};

export function preventOrphanMiddleDot(text: string): string {
  return text.replaceAll(" · ", "\u00a0· ");
}

export function hasScriptWrapper(text: string, kind: ScriptLineKind): boolean {
  const value = text.trim();

  if (value.length < 2) return false;

  return SCRIPT_WRAPPER_PAIRS[kind].some(([open, close]) => value.startsWith(open) && value.endsWith(close));
}

/** Remove one matching pair of outer quotation marks or parentheses before splitting multi-paragraph beats. */
export function stripOuterScriptWrapper(text: string, kind: ScriptLineKind): string {
  const value = text.trim();

  if (value.length < 2) return value;

  for (const [open, close] of SCRIPT_WRAPPER_PAIRS[kind]) {
    if (value.startsWith(open) && value.endsWith(close)) {
      return value.slice(open.length, value.length - close.length).trim();
    }
  }

  return value;
}
