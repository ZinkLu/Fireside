import type { ThemeVariables } from "@fireside/theme";
import type { CSSProperties } from "react";

export interface ProceduralCoverStyle extends CSSProperties {
  "--cover-accent": string;
  "--cover-fire": string;
  "--cover-ground": string;
  "--cover-panel": string;
  "--cover-seal-ink": string;
  "--cover-weight": string;
  "--cover-angle": string;
  "--cover-fire-x": string;
  "--seal-turn": string;
}

function seedHash(value: string): number {
  let hash = 2166136261;

  for (const char of value) {
    hash ^= char.codePointAt(0) ?? 0;
    hash = Math.imul(hash, 16777619);
  }

  return hash >>> 0;
}

export function sealInitial(title: string): string {
  for (const char of title.trim()) {
    if (/^[\p{L}\p{N}]$/u.test(char)) return char;
  }

  return "·";
}

export function shouldShowCoverImage(
  coverImage: { src: string } | null | undefined,
  failedSrc: string | null,
): boolean {
  return Boolean(coverImage?.src) && failedSrc !== coverImage?.src;
}

export function proceduralCoverVariables(seed: string, variables: ThemeVariables = {}): ProceduralCoverStyle {
  const hash = seedHash(seed);

  return {
    "--cover-accent": variables["--accent"] ?? "var(--accent)",
    "--cover-fire": variables["--fire"] ?? "var(--fire)",
    "--cover-ground": variables["--bg-sunken"] ?? "var(--bg-sunken)",
    "--cover-panel": variables["--bg-panel"] ?? "var(--bg-panel)",
    "--cover-seal-ink": variables["--on-accent"] ?? "var(--on-accent)",
    "--cover-weight": `${String(16 + (hash % 8) * 2)}%`,
    "--cover-angle": `${String(135 + (hash % 6) * 15)}deg`,
    "--cover-fire-x": `${String(68 + (hash % 5) * 5)}%`,
    "--seal-turn": `${String((hash % 7) - 3)}deg`,
  };
}
