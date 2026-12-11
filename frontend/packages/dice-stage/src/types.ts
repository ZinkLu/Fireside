export type DieSides = 4 | 6 | 8 | 10 | 12 | 20;

export type DieModelKey = "D4" | "D6" | "D8" | "D10" | "D10T" | "D10U" | "D12" | "D20";

export type TrayDieKind = "D4" | "D6" | "D8" | "D10" | "D10T" | "D10U" | "D12" | "D20" | "TOKEN";

export interface TrayDieSpec {
  readonly kind: TrayDieKind;
  readonly sides: number;
  /** Authoritative target value once resolved (1..sides for standard/token, 0..9 for D10T/D10U), or null while awaiting server roll. */
  readonly value: number | null;
  /** Subtle warm gold accent on the tens die of a D100 percentile pair. */
  readonly secondaryTint?: boolean;
}

export function isDieSides(sides: number): sides is DieSides {
  return sides === 4 || sides === 6 || sides === 8 || sides === 10 || sides === 12 || sides === 20;
}
