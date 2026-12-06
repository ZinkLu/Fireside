import type { ThemeVariables } from "@fireside/theme";
import type { CSSProperties } from "react";

export interface ProceduralCoverStyle extends CSSProperties {
  "--gap-t-cover-accent": string;
  "--gap-t-cover-fire": string;
  "--gap-t-cover-ground": string;
  "--gap-t-cover-panel": string;
  "--gap-t-cover-seal-ink": string;
  "--gap-t-cover-weight": string;
  "--gap-t-cover-angle": string;
  "--gap-t-cover-fire-x": string;
  "--gap-t-seal-turn": string;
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
    "--gap-t-cover-accent": variables["--accent"] ?? "var(--accent)",
    "--gap-t-cover-fire": variables["--fire"] ?? "var(--fire)",
    "--gap-t-cover-ground": variables["--bg-sunken"] ?? "var(--bg-sunken)",
    "--gap-t-cover-panel": variables["--bg-panel"] ?? "var(--bg-panel)",
    "--gap-t-cover-seal-ink": variables["--on-accent"] ?? "var(--on-accent)",
    "--gap-t-cover-weight": `${String(16 + (hash % 8) * 2)}%`,
    "--gap-t-cover-angle": `${String(135 + (hash % 6) * 15)}deg`,
    "--gap-t-cover-fire-x": `${String(68 + (hash % 5) * 5)}%`,
    "--gap-t-seal-turn": `${String((hash % 7) - 3)}deg`,
  };
}
