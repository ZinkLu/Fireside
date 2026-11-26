export function preventOrphanMiddleDot(text: string): string {
  return text.replaceAll(" · ", "\u00a0· ");
}

export function hasScriptWrapper(text: string, kind: "speech" | "action"): boolean {
  const value = text.trim();

  if (value.length < 2) return false;

  const pairs: readonly (readonly [string, string])[] = kind === "speech"
    ? [["「", "」"], ["“", "”"], ["‘", "’"], ["\"", "\""], ["'", "'"]]
    : [["（", "）"], ["(", ")"]];

  return pairs.some(([open, close]) => value.startsWith(open) && value.endsWith(close));
}
